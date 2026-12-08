//go:build queueintegration

package postgres

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/smofktn/watchbrief/backend/internal/domain"
	"github.com/smofktn/watchbrief/backend/internal/usecase"
)

type heartbeatAckLossDB struct {
	*pgxpool.Pool
	loseNext bool
}

func (d *heartbeatAckLossDB) Exec(ctx context.Context, query string, args ...any) (pgconn.CommandTag, error) {
	tag, err := d.Pool.Exec(ctx, query, args...)
	if err == nil && d.loseNext && strings.Contains(query, "-- name: UpdateGenerationHeartbeat") {
		d.loseNext = false
		return tag, errors.New("private heartbeat acknowledgement lost")
	}
	return tag, err
}

func TestGenerationHeartbeat(t *testing.T) {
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
	stage := func(label string) { fmt.Println("heartbeat_stage=" + label) }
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
	id := func(n int) string { return fmt.Sprintf("%026d", 150000+n) }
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
	readBeat := func() time.Time {
		t.Helper()
		var value time.Time
		if admin.QueryRow(ctx, "SELECT heartbeat_at FROM app.generation_attempts WHERE id=$1", claim.AttemptID).Scan(&value) != nil {
			t.Fatal("heartbeat read failed")
		}
		return value.UTC()
	}
	record := func(store usecase.GenerationHeartbeatStore, beat time.Time) error {
		t.Helper()
		return (usecase.HeartbeatGeneration{Store: store, Clock: func() time.Time { return beat }}).Execute(ctx, claim.AttemptID)
	}
	recordUnknown := func(store usecase.GenerationHeartbeatStore, attemptID string, beat time.Time) error {
		t.Helper()
		return (usecase.HeartbeatGeneration{Store: store, Clock: func() time.Time { return beat }}).Execute(ctx, attemptID)
	}
	store := NewGenerationHeartbeatStore(worker)
	first := startedAt.Add(time.Second)
	if err = record(store, first); err != nil || !readBeat().Equal(first) {
		t.Fatal("first heartbeat was not saved")
	}
	stage("first_saved")
	if err = record(store, first); err != nil || !readBeat().Equal(first) {
		t.Fatal("same timestamp retry changed the heartbeat")
	}
	if err = record(store, startedAt); err != nil || !readBeat().Equal(first) {
		t.Fatal("older heartbeat moved the saved timestamp backwards")
	}
	stage("replay_monotonic")
	second := first.Add(time.Second)
	if err = record(store, second); err != nil || !readBeat().Equal(second) {
		t.Fatal("newer heartbeat did not advance")
	}
	lostAck := &heartbeatAckLossDB{Pool: worker, loseNext: true}
	third := second.Add(time.Second)
	if err = record(NewGenerationHeartbeatStore(lostAck), third); err != domain.ErrGenerationHeartbeat || !readBeat().Equal(third) {
		t.Fatal("uncertain heartbeat acknowledgement was not mapped or persisted")
	}
	if err = record(store, third); err != nil || !readBeat().Equal(third) {
		t.Fatal("same heartbeat could not recover an uncertain acknowledgement")
	}
	stage("ack_recovered")
	if err = record(store, startedAt.Add(-time.Microsecond)); err != domain.ErrGenerationHeartbeat || !readBeat().Equal(third) {
		t.Fatal("pre-start heartbeat was accepted or changed the saved value")
	}
	stage("prestart_rejected")
	if err = recordUnknown(store, id(999), third); err != domain.ErrGenerationHeartbeat || scalar("SELECT count(*)::text FROM app.generation_attempts WHERE id=$1", id(999)) != "0" {
		t.Fatal("unknown Attempt heartbeat was accepted")
	}
	stage("unknown_rejected")
	if scalar("SELECT has_column_privilege('watchbrief_worker','app.generation_attempts','heartbeat_at','UPDATE')::text") != "true" ||
		scalar("SELECT has_column_privilege('watchbrief_worker','app.generation_attempts','started_at','UPDATE')::text") != "false" ||
		scalar("SELECT has_column_privilege('watchbrief_worker','app.reports','body_markdown','SELECT')::text") != "false" {
		t.Fatal("Worker heartbeat grant widened beyond the existing least privilege")
	}
	stage("permissions")
	terminalAt := third.Add(time.Second)
	tx, e := admin.Begin(ctx)
	if e != nil {
		t.Fatal("terminal fixture begin failed")
	}
	_, e = tx.Exec(ctx, `UPDATE app.generation_attempts SET heartbeat_at=$1,finished_at=$1,status='failed',failure_type='unexpected_error' WHERE id=$2`, terminalAt, claim.AttemptID)
	if e == nil {
		_, e = tx.Exec(ctx, "UPDATE app.generation_jobs SET status='failed' WHERE id=$1", claim.JobID)
	}
	if e != nil || tx.Commit(ctx) != nil {
		_ = tx.Rollback(ctx)
		t.Fatal("terminal state fixture failed")
	}
	if err = record(store, terminalAt.Add(time.Second)); err != domain.ErrGenerationHeartbeat || !readBeat().Equal(terminalAt) {
		t.Fatal("terminal Attempt accepted heartbeat or changed its timestamp")
	}
	stage("terminal_rejected")
	if scalar("SELECT status FROM app.generation_jobs WHERE id=$1", claim.JobID) != "failed" ||
		scalar("SELECT status FROM app.generation_attempts WHERE id=$1", claim.AttemptID) != "failed" ||
		scalar("SELECT count(*)::text FROM app.reports WHERE generation_attempt_id=$1", claim.AttemptID) != "0" ||
		scalar(settingsSQL, id(1)) != settingsBefore || scalar(historySQL, id(0), id(999)) != historyBefore {
		t.Fatal("heartbeat changed unrelated settings, Job history, Report data, or prior history")
	}
	stage("unchanged")
	stage("complete")
}
