//go:build queueintegration

package postgres

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/smofktn/watchbrief/backend/internal/domain"
	"github.com/smofktn/watchbrief/backend/internal/usecase"
)

type failureFaultDB struct {
	pool *pgxpool.Pool
	mode string
}
type failureFaultTx struct {
	pgx.Tx
	mode string
}

func (d failureFaultDB) BeginTx(c context.Context, o pgx.TxOptions) (pgx.Tx, error) {
	tx, e := d.pool.BeginTx(c, o)
	if e != nil {
		return nil, e
	}
	return failureFaultTx{tx, d.mode}, nil
}
func (tx failureFaultTx) Exec(c context.Context, q string, a ...any) (pgconn.CommandTag, error) {
	if tx.mode == "rollback" && strings.Contains(q, "-- name: FailGenerationJobPersistence") {
		return tx.Tx.Exec(c, "SELECT 1/0")
	}
	return tx.Tx.Exec(c, q, a...)
}
func (tx failureFaultTx) Commit(c context.Context) error {
	e := tx.Tx.Commit(c)
	if e == nil && tx.mode == "ack" {
		return errors.New("private ack lost")
	}
	return e
}

func TestGenerationFailure(t *testing.T) {
	path := os.Getenv("WATCHBRIEF_QUEUE_TEST_CONFIG")
	if path == "" {
		t.Skip("dedicated heartbeat verification only")
	}
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 || !strings.HasPrefix(filepath.Clean(path), "/tmp/watchbrief-issue17-") {
		t.Fatal("unsafe private configuration")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal("private configuration unavailable")
	}
	var cfg struct {
		Admin     string `json:"admin_dsn"`
		Scheduler string `json:"scheduler_dsn"`
		Worker    string `json:"worker_dsn"`
		Owner     string `json:"owner_id"`
		Project   string `json:"project"`
	}
	if json.Unmarshal(raw, &cfg) != nil || !strings.HasPrefix(cfg.Project, "watchbrief-verify-") || !domain.ValidIdentifier(cfg.Owner) {
		t.Fatal("invalid isolated configuration")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	stage := func(label string) { fmt.Println("failure_stage=" + label) }
	connect := func(dsn, role string) *pgxpool.Pool {
		t.Helper()
		parsed, e := pgxpool.ParseConfig(dsn)
		if e != nil || parsed.ConnConfig.Host != "127.0.0.1" || parsed.ConnConfig.Port == 5432 || parsed.ConnConfig.Database != "watchbrief" || parsed.ConnConfig.User != role {
			t.Fatal("not an isolated endpoint")
		}
		pool, e := pgxpool.NewWithConfig(ctx, parsed)
		if e != nil {
			t.Fatal("connection failed")
		}
		t.Cleanup(pool.Close)
		var actual string
		if pool.QueryRow(ctx, "SELECT current_user").Scan(&actual) != nil || actual != role {
			t.Fatal("wrong effective role")
		}
		return pool
	}
	admin := connect(cfg.Admin, "postgres")
	worker := connect(cfg.Worker, "watchbrief_worker")
	id := func(n int) string { return fmt.Sprintf("%026d", 160000+n) }
	at := time.Now().UTC().Truncate(time.Microsecond)
	startedAt := at.Add(time.Second)
	historySQL := `SELECT json_build_object(
  'jobs',(SELECT coalesce(json_agg(j ORDER BY id),'[]') FROM app.generation_jobs j WHERE id < $1 OR id > $2),
  'attempts',(SELECT coalesce(json_agg(a ORDER BY id),'[]') FROM app.generation_attempts a WHERE id < $1 OR id > $2),
  'reports',(SELECT coalesce(json_agg(r ORDER BY id),'[]') FROM app.reports r WHERE generation_attempt_id IS NULL OR generation_attempt_id < $1 OR generation_attempt_id > $2))::text`
	var historyBefore string
	if admin.QueryRow(ctx, historySQL, id(0), id(999)).Scan(&historyBefore) != nil {
		t.Fatal("history baseline unavailable")
	}
	execAdmin := func(query string, args ...any) {
		t.Helper()
		if _, e := admin.Exec(ctx, query, args...); e != nil {
			t.Fatal("fictional setup failed")
		}
	}
	var scalar func(string, ...any) string
	scalar = func(query string, args ...any) string {
		t.Helper()
		var value string
		if admin.QueryRow(ctx, query, args...).Scan(&value) != nil {
			t.Fatal("fictional read failed")
		}
		return value
	}
	stage("connections")
	execAdmin("INSERT INTO app.collections(id,user_id,name,enabled) VALUES($1,$2,'heartbeat synthetic collection',true)", id(1), cfg.Owner)
	stage("collection")
	execAdmin("INSERT INTO app.watch_targets(id,collection_id,name,enabled) VALUES($1,$2,'heartbeat synthetic target',true)", id(101), id(1))
	stage("target")
	execAdmin("INSERT INTO app.collection_schedules(id,collection_id,cron_expression) VALUES($1,$2,'0 9 * * *')", id(201), id(1))
	stage("schedule")
	settingsSQL := `SELECT json_build_object('collection',to_jsonb(c),'target',to_jsonb(t),'schedule',to_jsonb(s))::text
FROM app.collections c JOIN app.watch_targets t ON t.collection_id=c.id JOIN app.collection_schedules s ON s.collection_id=c.id WHERE c.id=$1`
	settingsBefore := scalar(settingsSQL, id(1))
	enqueue := usecase.EnqueueGeneration{
		Store: NewGenerationEnqueueStore(connect(cfg.Scheduler, "watchbrief_scheduler")), Clock: func() time.Time { return at },
	}
	jobID := id(301)
	if _, err = enqueue.Execute(ctx, domain.GenerationEnqueue{
		JobID: jobID, CollectionID: id(1), Version: "1", ScheduleID: id(201), ScheduledAt: at.AddDate(-100, 0, 0),
	}); err != nil {
		t.Fatal("heartbeat fixture enqueue failed")
	}
	stage("enqueued")
	claim, err := (usecase.ClaimGeneration{
		Store: NewGenerationQueueStore(worker), Clock: func() time.Time { return startedAt },
	}).Execute(ctx, id(501))
	if err != nil {
		stage("claim_error")
		t.Fatal("heartbeat fixture claim failed")
	}
	if claim == nil {
		stage("claim_empty")
		t.Fatal("heartbeat fixture claim failed")
	}
	if claim.JobID != jobID || claim.AttemptID != id(501) || !claim.StartedAt.Equal(startedAt) {
		stage("claim_mismatch")
		t.Fatal("heartbeat fixture claim failed")
	}
	stage("claimed")

	childrenSQL := `SELECT json_build_object('targets',(SELECT coalesce(json_agg(t ORDER BY id),'[]') FROM app.report_target_results t WHERE id < $1 OR id > $2),'facts',(SELECT coalesce(json_agg(t ORDER BY id),'[]') FROM app.report_facts t WHERE id < $1 OR id > $2),'sources',(SELECT coalesce(json_agg(t ORDER BY id),'[]') FROM app.report_sources t WHERE id < $1 OR id > $2),'links',(SELECT coalesce(json_agg(t ORDER BY id),'[]') FROM app.fact_sources t WHERE id < $1 OR id > $2),'failures',(SELECT coalesce(json_agg(t ORDER BY id),'[]') FROM app.report_source_failures t WHERE id < $1 OR id > $2))::text`
	childrenBefore := scalar(childrenSQL, id(0), id(999))
	store := NewGenerationFailureStore(worker)
	fail := func(db *GenerationFailureStore, c *domain.GenerationClaim, k string, at time.Time) error {
		return (usecase.FailGeneration{Store: db, Clock: func() time.Time { return at }}).Execute(ctx, c.JobID, c.AttemptID, k)
	}
	checkFailed := func(c *domain.GenerationClaim, k string, at time.Time) {
		t.Helper()
		if scalar("SELECT status FROM app.generation_jobs WHERE id=$1", c.JobID) != "failed" || scalar("SELECT failure_type FROM app.generation_attempts WHERE id=$1", c.AttemptID) != k {
			t.Fatal("failure states mismatch")
		}
		var finish, beat time.Time
		if admin.QueryRow(ctx, "SELECT finished_at,heartbeat_at FROM app.generation_attempts WHERE id=$1", c.AttemptID).Scan(&finish, &beat) != nil || !finish.Equal(at) || !beat.Equal(at) {
			t.Fatal("failure times mismatch")
		}
	}
	stage("guards")
	if fail(store, claim, "ai_error", startedAt.Add(-time.Microsecond)) != domain.ErrGenerationFailure {
		t.Fatal("prestart accepted")
	}
	if store.FailGeneration(ctx, id(999), claim.AttemptID, "ai_error", startedAt) != domain.ErrGenerationFailure || store.FailGeneration(ctx, jobID, id(999), "ai_error", startedAt) != domain.ErrGenerationFailure {
		t.Fatal("unknown or mismatch accepted")
	}
	first := startedAt.Add(time.Second)
	if fail(store, claim, "ai_error", first) != nil {
		t.Fatal("first failure save failed")
	}
	checkFailed(claim, "ai_error", first)
	if fail(store, claim, "ai_error", first.Add(time.Hour)) != nil {
		t.Fatal("same failure replay failed")
	}
	checkFailed(claim, "ai_error", first)
	if fail(store, claim, "invalid_output", first) != domain.ErrGenerationFailure {
		t.Fatal("different classification overwrote result")
	}
	if (usecase.HeartbeatGeneration{Store: NewGenerationHeartbeatStore(worker), Clock: func() time.Time { return first.Add(time.Second) }}).Execute(ctx, claim.AttemptID) != domain.ErrGenerationHeartbeat {
		t.Fatal("heartbeat revived failure")
	}
	stage("replay")
	next := func(n int) *domain.GenerationClaim {
		t.Helper()
		execAdmin("INSERT INTO app.collections(id,user_id,name,enabled) VALUES($1,$2,'synthetic failure collection',true)", id(n), cfg.Owner)
		execAdmin("INSERT INTO app.watch_targets(id,collection_id,name,enabled) VALUES($1,$2,'synthetic failure target',true)", id(n+100), id(n))
		execAdmin("INSERT INTO app.collection_schedules(id,collection_id,cron_expression) VALUES($1,$2,'0 9 * * *')", id(n+200), id(n))
		if _, e := (usecase.EnqueueGeneration{Store: enqueue.Store, Clock: func() time.Time { return at }}).Execute(ctx, domain.GenerationEnqueue{JobID: id(n + 300), CollectionID: id(n), Version: "1", ScheduleID: id(n + 200), ScheduledAt: at.AddDate(-100, 0, 0)}); e != nil {
			t.Fatal("failure enqueue failed")
		}
		c, e := (usecase.ClaimGeneration{Store: NewGenerationQueueStore(worker), Clock: func() time.Time { return startedAt }}).Execute(ctx, id(n+500))
		if e != nil || c == nil || c.JobID != id(n+300) {
			t.Fatal("failure claim failed")
		}
		return c
	}
	c := next(2)
	if fail(NewGenerationFailureStore(failureFaultDB{worker, "rollback"}), c, "invalid_output", first) != domain.ErrGenerationFailure || scalar("SELECT status FROM app.generation_jobs WHERE id=$1", c.JobID) != "running" || scalar("SELECT status FROM app.generation_attempts WHERE id=$1", c.AttemptID) != "running" {
		t.Fatal("partial failure survived rollback")
	}
	if fail(store, c, "invalid_output", first) != nil {
		t.Fatal("rollback retry failed")
	}
	checkFailed(c, "invalid_output", first)
	stage("rollback")
	c = next(3)
	if fail(NewGenerationFailureStore(failureFaultDB{worker, "ack"}), c, "unexpected_error", first) != domain.ErrGenerationFailure {
		t.Fatal("ack loss not hidden")
	}
	checkFailed(c, "unexpected_error", first)
	if fail(store, c, "unexpected_error", first.Add(time.Minute)) != nil {
		t.Fatal("ack retry failed")
	}
	checkFailed(c, "unexpected_error", first)
	stage("ack")
	c = next(4)
	errs := make([]error, 8)
	var wg sync.WaitGroup
	for i := range errs {
		wg.Add(1)
		go func(i int) { defer wg.Done(); errs[i] = fail(store, c, "ai_error", first) }(i)
	}
	wg.Wait()
	for _, e := range errs {
		if e != nil {
			t.Fatal("parallel replay failed")
		}
	}
	checkFailed(c, "ai_error", first)
	stage("parallel")
	c = next(5)
	beat := usecase.HeartbeatGeneration{Store: NewGenerationHeartbeatStore(worker), Clock: func() time.Time { return first }}
	if beat.Execute(ctx, c.AttemptID) != nil || fail(store, c, "ai_error", startedAt) != domain.ErrGenerationFailure {
		t.Fatal("new heartbeat was overwritten by old finish")
	}
	// Actual heartbeat/failure race: either heartbeat wins first, or sees failed.
	var heartbeatErr, failureErr error
	wg.Add(2)
	go func() { defer wg.Done(); heartbeatErr = beat.Execute(ctx, c.AttemptID) }()
	go func() { defer wg.Done(); failureErr = fail(store, c, "ai_error", first.Add(time.Second)) }()
	wg.Wait()
	if failureErr != nil || (heartbeatErr != nil && heartbeatErr != domain.ErrGenerationHeartbeat) {
		t.Fatal("heartbeat failure race failed")
	}
	checkFailed(c, "ai_error", first.Add(time.Second))
	stage("heartbeat_race")
	resultFor := func(c *domain.GenerationClaim, n int) domain.GenerationResult {
		var snap struct {
			Targets []struct {
				ID           string `json:"id"`
				Name         string `json:"name"`
				DisplayOrder int32  `json:"display_order"`
			}
		}
		if json.Unmarshal(c.InputSnapshot, &snap) != nil || len(snap.Targets) != 1 {
			t.Fatal("result fixture snapshot invalid")
		}
		target := snap.Targets[0]
		return domain.GenerationResult{ReportID: id(n + 700), BodyMarkdown: "# Synthetic failure race report", UpdatesStartedAt: c.StartedAt, Targets: []domain.GenerationTargetResult{{ID: id(n + 800), TargetID: target.ID, TargetName: target.Name, DisplayOrder: target.DisplayOrder, Status: "調査できませんでした", SourceFailures: []domain.GenerationSourceFailure{{ID: id(n + 900), Kind: "discovered", Name: "synthetic unavailable source", URL: "https://example.org/", Reason: "synthetic unavailable"}}}}}
	}
	complete := func(c *domain.GenerationClaim, r domain.GenerationResult) error {
		return (usecase.CompleteGeneration{Store: NewGenerationCompletionStore(worker), Clock: func() time.Time { return first.Add(time.Minute) }}).Execute(ctx, *c, r)
	}
	// Both deterministic orders plus an actual concurrent completion/failure race.
	if complete(c, resultFor(c, 5)) != domain.ErrGenerationCompletionFinished {
		t.Fatal("completion revived failed attempt")
	}
	c = next(6)
	if complete(c, resultFor(c, 6)) != nil || fail(store, c, "ai_error", first) != domain.ErrGenerationFailure {
		t.Fatal("failure overwrote success")
	}
	c = next(7)
	var successErr error
	wg.Add(2)
	go func() { defer wg.Done(); successErr = complete(c, resultFor(c, 7)) }()
	go func() { defer wg.Done(); failureErr = fail(store, c, "ai_error", first.Add(time.Minute)) }()
	wg.Wait()
	status := scalar("SELECT status FROM app.generation_jobs WHERE id=$1", c.JobID)
	if status == "failed" {
		if failureErr != nil || successErr != domain.ErrGenerationCompletionFinished || scalar("SELECT count(*)::text FROM app.reports WHERE generation_attempt_id=$1", c.AttemptID) != "0" {
			t.Fatal("failure winner did not exclude completion")
		}
	} else if status == "succeeded" {
		if successErr != nil || failureErr != domain.ErrGenerationFailure || scalar("SELECT count(*)::text FROM app.reports WHERE generation_attempt_id=$1", c.AttemptID) != "1" {
			t.Fatal("success winner did not exclude failure")
		}
	} else {
		t.Fatal("race left nonterminal state")
	}
	stage("completion_race")
	if scalar(settingsSQL, id(1)) != settingsBefore || scalar(historySQL, id(0), id(999)) != historyBefore || scalar(childrenSQL, id(0), id(999)) != childrenBefore {
		t.Fatal("existing settings or history changed")
	}
	stage("complete")
}
