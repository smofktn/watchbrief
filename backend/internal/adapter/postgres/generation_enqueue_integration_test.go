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
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/smofktn/watchbrief/backend/internal/adapter/postgres/generated"
	"github.com/smofktn/watchbrief/backend/internal/domain"
	"github.com/smofktn/watchbrief/backend/internal/usecase"
)

type enqueueFaultDB struct {
	pool *pgxpool.Pool
	mode string
}
type enqueueFaultTx struct {
	pgx.Tx
	mode string
}

func (d enqueueFaultDB) BeginTx(c context.Context, o pgx.TxOptions) (pgx.Tx, error) {
	tx, e := d.pool.BeginTx(c, o)
	if e != nil {
		return nil, e
	}
	return enqueueFaultTx{tx, d.mode}, nil
}
func (tx enqueueFaultTx) Exec(c context.Context, q string, a ...any) (pgconn.CommandTag, error) {
	if tx.mode == "insert" && strings.Contains(q, "-- name: InsertEnqueuedGeneration") {
		return tx.Tx.Exec(c, "SELECT 1/0")
	}
	return tx.Tx.Exec(c, q, a...)
}
func (tx enqueueFaultTx) Commit(c context.Context) error {
	e := tx.Tx.Commit(c)
	if e == nil && tx.mode == "ack" {
		return errors.New("private commit acknowledgement lost")
	}
	return e
}

type completionFaultDB struct {
	*pgxpool.Pool
	mode string
}
type completionFaultTx struct {
	pgx.Tx
	mode string
}

func (d completionFaultDB) BeginTx(c context.Context, o pgx.TxOptions) (pgx.Tx, error) {
	tx, err := d.Pool.BeginTx(c, o)
	if err != nil {
		return nil, err
	}
	return completionFaultTx{tx, d.mode}, nil
}
func (tx completionFaultTx) Exec(c context.Context, q string, a ...any) (pgconn.CommandTag, error) {
	if tx.mode == "insert" && strings.Contains(q, "-- name: InsertGenerationFactSource") {
		return tx.Tx.Exec(c, "SELECT 1/0")
	}
	return tx.Tx.Exec(c, q, a...)
}
func (tx completionFaultTx) Commit(c context.Context) error {
	err := tx.Tx.Commit(c)
	if err == nil && tx.mode == "ack" {
		return errors.New("private completion acknowledgement lost")
	}
	return err
}

func TestGenerationEnqueue(t *testing.T) {
	path := os.Getenv("WATCHBRIEF_QUEUE_TEST_CONFIG")
	if path == "" {
		t.Skip("dedicated queue verification only")
	}
	info, e := os.Lstat(path)
	if e != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 || !strings.HasPrefix(filepath.Clean(path), "/tmp/watchbrief-issue17-") {
		t.Fatal("unsafe private configuration")
	}
	raw, e := os.ReadFile(path)
	if e != nil {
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
	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()
	stage := func(s string) { fmt.Println("enqueue_stage=" + s) }
	stage("connections")
	connect := func(dsn, role string) *pgxpool.Pool {
		c, e := pgxpool.ParseConfig(dsn)
		if e != nil || c.ConnConfig.Host != "127.0.0.1" || c.ConnConfig.Port == 5432 || c.ConnConfig.Database != "watchbrief" || c.ConnConfig.User != role {
			t.Fatal("not an isolated endpoint")
		}
		c.MaxConns = 12
		p, e := pgxpool.NewWithConfig(ctx, c)
		if e != nil {
			t.Fatal("connection failed")
		}
		t.Cleanup(p.Close)
		var actual string
		if p.QueryRow(ctx, "SELECT current_user").Scan(&actual) != nil || actual != role {
			t.Fatal("wrong effective role")
		}
		return p
	}
	admin, scheduler, worker := connect(cfg.Admin, "postgres"), connect(cfg.Scheduler, "watchbrief_scheduler"), connect(cfg.Worker, "watchbrief_worker")
	exec := func(q string, a ...any) {
		t.Helper()
		if _, e := admin.Exec(ctx, q, a...); e != nil {
			t.Fatal("fictional setup failed")
		}
	}
	scalar := func(q string, a ...any) string {
		t.Helper()
		var v string
		if admin.QueryRow(ctx, q, a...).Scan(&v) != nil {
			t.Fatal("fictional read failed")
		}
		return v
	}
	id := func(n int) string { return fmt.Sprintf("%026d", 130000+n) }
	at := time.Now().UTC().Truncate(time.Microsecond)
	historySQL := `SELECT json_build_object('jobs',(SELECT coalesce(json_agg(j ORDER BY id),'[]') FROM app.generation_jobs j WHERE id < $1 OR id > $2),'attempts',(SELECT coalesce(json_agg(a ORDER BY id),'[]') FROM app.generation_attempts a WHERE id < $1 OR id > $2),'reports',(SELECT coalesce(json_agg(r ORDER BY id),'[]') FROM app.reports r WHERE generation_attempt_id IS NULL OR generation_attempt_id < $1 OR generation_attempt_id > $2))::text`
	history := scalar(historySQL, id(0), id(999))
	fixture := func(n int) domain.GenerationEnqueue {
		exec("INSERT INTO app.collections(id,user_id,name,enabled) VALUES($1,$2,'fictional scheduled collection',true)", id(n), cfg.Owner)
		exec("INSERT INTO app.watch_targets(id,collection_id,name,enabled) VALUES($1,$2,'fictional target',true)", id(100+n), id(n))
		exec("INSERT INTO app.collection_schedules(id,collection_id,cron_expression) VALUES($1,$2,'0 9 * * *')", id(200+n), id(n))
		return domain.GenerationEnqueue{JobID: id(300 + n), CollectionID: id(n), ScheduleID: id(200 + n), Version: "1", ScheduledAt: at.Add(-time.Hour)}
	}
	uc := usecase.EnqueueGeneration{Store: NewGenerationEnqueueStore(scheduler), Clock: func() time.Time { return at }}
	save := func(in domain.GenerationEnqueue) *domain.EnqueuedGeneration {
		t.Helper()
		v, e := uc.Execute(ctx, in)
		if e != nil {
			t.Fatal("enqueue failed")
		}
		return v
	}
	count := func(in domain.GenerationEnqueue) string {
		return scalar("SELECT count(*)::text FROM app.generation_jobs WHERE collection_id=$1", in.CollectionID)
	}
	stage("saved")
	in := fixture(1)
	v := save(in)
	if v == nil || v.Recovered || v.JobID != in.JobID || !v.QueuedAt.Equal(at) || !v.ScheduledAt.Equal(in.ScheduledAt) {
		t.Fatal("first save mismatch")
	}
	frozen := scalar("SELECT input_snapshot::text FROM app.generation_jobs WHERE id=$1", in.JobID)
	claim, e := (usecase.ClaimGeneration{Store: NewGenerationQueueStore(worker), Clock: func() time.Time { return at }}).Execute(ctx, id(501))
	if e != nil || claim == nil || claim.JobID != in.JobID || string(claim.InputSnapshot) != frozen || claim.CollectionName != "fictional scheduled collection" {
		t.Fatal("saved input did not reach claim")
	}
	exec("UPDATE app.collections SET enabled=false,name='changed',version=version+1 WHERE id=$1", in.CollectionID)
	exec("UPDATE app.watch_targets SET name='changed target' WHERE collection_id=$1", in.CollectionID)
	v = save(in)
	if v == nil || !v.Recovered || v.JobID != in.JobID || count(in) != "1" || scalar("SELECT input_snapshot::text FROM app.generation_jobs WHERE id=$1", in.JobID) != frozen {
		t.Fatal("replay altered frozen input")
	}
	stage("schedule_match")
	candidate := at.Truncate(time.Minute)
	jst := candidate.In(time.FixedZone("Asia/Tokyo", 9*60*60))
	matchingExpression := fmt.Sprintf("%d %d * * *", jst.Minute(), jst.Hour())
	nonmatchingExpression := fmt.Sprintf("%d %d * * *", (jst.Minute()+1)%60, jst.Hour())
	matching := fixture(21)
	nonmatching := fixture(22)
	off := fixture(23)
	missing := fixture(24)
	exec("UPDATE app.collection_schedules SET cron_expression=$1 WHERE collection_id=$2", matchingExpression, matching.CollectionID)
	exec("UPDATE app.collection_schedules SET cron_expression=$1 WHERE collection_id=$2", nonmatchingExpression, nonmatching.CollectionID)
	exec("UPDATE app.collections SET enabled=false WHERE id=$1", off.CollectionID)
	exec("DELETE FROM app.collection_schedules WHERE collection_id=$1", missing.CollectionID)
	scheduleRun := usecase.ScheduleGenerationJobs{
		Reader: NewGenerationScheduleStore(scheduler), Enqueue: NewGenerationEnqueueStore(scheduler),
		Clock: func() time.Time { return at },
		NewID: func() (string, error) { return id(721), nil },
	}
	if e = scheduleRun.Execute(ctx, candidate); e != nil {
		t.Fatal("matching schedule run failed")
	}
	scheduleJobID := scalar("SELECT id FROM app.generation_jobs WHERE collection_id=$1 AND scheduled_at=$2", matching.CollectionID, candidate)
	scheduleSnapshot := scalar("SELECT input_snapshot::text FROM app.generation_jobs WHERE id=$1", scheduleJobID)
	if scheduleJobID == "" || count(matching) != "1" || count(nonmatching) != "0" || count(off) != "0" || count(missing) != "0" {
		t.Fatal("schedule selection created an unexpected Job")
	}
	scheduledClaim, e := (usecase.ClaimGeneration{Store: NewGenerationQueueStore(worker), Clock: func() time.Time { return at }}).Execute(ctx, id(525))
	if e != nil || scheduledClaim == nil || scheduledClaim.JobID != scheduleJobID || string(scheduledClaim.InputSnapshot) != scheduleSnapshot {
		t.Fatal("scheduled snapshot did not reach the existing claim")
	}
	stage("completion_saved")
	result := domain.GenerationResult{
		ReportID: id(730), BodyMarkdown: "# Fictional report\n\nStable synthetic body", SummaryMarkdown: "Stable synthetic summary",
		UpdatesStartedAt: scheduledClaim.StartedAt,
		Targets: []domain.GenerationTargetResult{{
			ID: id(731), TargetID: id(121), TargetName: "fictional target", DisplayOrder: 0,
			Status: "重要な変化なし", AISummaryMarkdown: "Synthetic organization",
			Sources: []domain.GenerationSource{{ID: id(732), Kind: "discovered", Name: "synthetic public source", URL: "https://example.com/"}},
			Facts: []domain.GenerationFact{{ID: id(733), Kind: "current_state", ContentMarkdown: "Synthetic current state", DisplayOrder: 0,
				Sources: []domain.GenerationFactSource{{ID: id(734), SourceID: id(732)}},
			}},
			SourceFailures: []domain.GenerationSourceFailure{{ID: id(735), Kind: "discovered", Name: "unavailable synthetic source", URL: "https://example.org/", Reason: "private synthetic reason"}},
		}},
	}
	stage("completion_ready")
	preflight, e := worker.Begin(ctx)
	if e != nil {
		t.Fatal("completion preflight begin failed")
	}
	preflightQ := generated.New(preflight)
	preflightAttempt, e := preflightQ.LockGenerationAttemptCompletion(ctx, scheduledClaim.AttemptID)
	if e != nil {
		_ = preflight.Rollback(ctx)
		var dbError *pgconn.PgError
		if errors.As(e, &dbError) && (dbError.Code == "42501" || dbError.Code == "42601" || dbError.Code == "0A000" || dbError.Code == "42703" || dbError.Code == "42P01" || dbError.Code == "22023") {
			stage("completion_preflight_lock_" + dbError.Code)
		} else {
			stage("completion_attempt_lock_denied")
		}
		t.Fatal("completion Attempt lock denied")
	}
	preflightJob, e := preflightQ.LockGenerationJobCompletion(ctx, scheduledClaim.JobID)
	if e != nil {
		_ = preflight.Rollback(ctx)
		stage("completion_job_lock_denied")
		t.Fatal("completion Job lock denied")
	}
	if preflightAttempt.GenerationJobID != scheduledClaim.JobID {
		_ = preflight.Rollback(ctx)
		stage("completion_preflight_state_error")
		t.Fatal("completion Attempt parent mismatch")
	}
	if preflightAttempt.AttemptStatus != "running" || preflightJob.JobStatus != "running" || !preflightAttempt.StartedAt.Time.Equal(scheduledClaim.StartedAt) ||
		at.Add(time.Second).Before(preflightAttempt.HeartbeatAt.Time) || preflightAttempt.StartedAt.Time.Before(preflightJob.QueuedAt.Time) {
		_ = preflight.Rollback(ctx)
		stage("completion_preflight_state_error")
		t.Fatal("completion preflight state mismatch")
	}
	if _, e = preflightQ.GenerationCompletionReportID(ctx, scheduledClaim.AttemptID); !errors.Is(e, pgx.ErrNoRows) {
		_ = preflight.Rollback(ctx)
		stage("completion_preflight_report_error")
		t.Fatal("completion unexpectedly has an existing Report")
	}
	_ = preflight.Rollback(ctx)
	stage("completion_preflight_ok")
	completeAt := at.Add(time.Second)
	complete := usecase.CompleteGeneration{
		Store: NewGenerationCompletionStore(completionFaultDB{Pool: worker, mode: "ack"}), Clock: func() time.Time { return completeAt },
	}
	if e = complete.Execute(ctx, *scheduledClaim, result); e != nil {
		state := scalar("SELECT j.status || ':' || a.status FROM app.generation_jobs j JOIN app.generation_attempts a ON a.generation_job_id=j.id WHERE j.id=$1", scheduledClaim.JobID)
		if strings.HasPrefix(state, "running:") {
			stage("completion_error_running")
		} else if strings.HasPrefix(state, "failed:") {
			stage("completion_error_failed")
		} else {
			stage("completion_error_other")
		}
		t.Fatal("atomic Report completion or uncertain-commit recovery failed")
	}
	stage("completion_first_saved")
	completionState := scalar("SELECT j.status || ':' || a.status || ':' || coalesce(r.id,'') FROM app.generation_jobs j JOIN app.generation_attempts a ON a.generation_job_id=j.id LEFT JOIN app.reports r ON r.generation_attempt_id=a.id WHERE j.id=$1", scheduledClaim.JobID)
	if completionState != "succeeded:succeeded:"+result.ReportID || scalar("SELECT count(*)::text FROM app.report_target_results WHERE report_id=$1", result.ReportID) != "1" ||
		scalar("SELECT count(*)::text FROM app.report_facts f JOIN app.report_target_results t ON t.id=f.report_target_result_id WHERE t.report_id=$1", result.ReportID) != "1" ||
		scalar("SELECT count(*)::text FROM app.report_sources s JOIN app.report_target_results t ON t.id=s.report_target_result_id WHERE t.report_id=$1", result.ReportID) != "1" ||
		scalar("SELECT count(*)::text FROM app.fact_sources fs JOIN app.report_facts f ON f.id=fs.report_fact_id JOIN app.report_target_results t ON t.id=f.report_target_result_id WHERE t.report_id=$1", result.ReportID) != "1" ||
		scalar("SELECT count(*)::text FROM app.report_source_failures sf JOIN app.report_target_results t ON t.id=sf.report_target_result_id WHERE t.report_id=$1", result.ReportID) != "1" {
		t.Fatal("Report hierarchy or success state was partially saved")
	}
	stage("completion_hierarchy")
	report, e := NewUserStore(admin).OwnedReport(ctx, cfg.Owner, result.ReportID)
	if e != nil || report.BodyMarkdown != result.BodyMarkdown || report.SummaryMarkdown != result.SummaryMarkdown {
		t.Fatal("existing Report reader could not read the saved body")
	}
	stage("completion_read")
	if e = (usecase.CompleteGeneration{Store: NewGenerationCompletionStore(worker), Clock: func() time.Time { return completeAt.Add(time.Second) }}).Execute(ctx, *scheduledClaim, result); e != nil ||
		scalar("SELECT count(*)::text FROM app.reports WHERE generation_attempt_id=$1", scheduledClaim.AttemptID) != "1" {
		t.Fatal("same result replay was not idempotent")
	}
	stage("completion_replay")
	otherResult := result
	otherResult.ReportID = id(736)
	if e = (usecase.CompleteGeneration{Store: NewGenerationCompletionStore(worker), Clock: func() time.Time { return completeAt.Add(2 * time.Second) }}).Execute(ctx, *scheduledClaim, otherResult); e != domain.ErrGenerationCompletionFinished {
		t.Fatal("different Report ID reused a completed Attempt")
	}
	failedInput := fixture(25)
	failedSaved := save(failedInput)
	if failedSaved == nil {
		t.Fatal("persistence failure fixture enqueue failed")
	}
	failedClaim, e := (usecase.ClaimGeneration{Store: NewGenerationQueueStore(worker), Clock: func() time.Time { return at.Add(2 * time.Second) }}).Execute(ctx, id(526))
	if e != nil || failedClaim == nil || failedClaim.JobID != failedSaved.JobID {
		t.Fatal("persistence failure fixture claim failed")
	}
	stage("completion_failure_claimed")
	failedResult := result
	failedResult.ReportID = id(740)
	failedResult.Targets = append([]domain.GenerationTargetResult(nil), result.Targets...)
	failedResult.Targets[0].ID = id(741)
	failedResult.Targets[0].TargetID = id(125)
	failedResult.Targets[0].Sources = append([]domain.GenerationSource(nil), result.Targets[0].Sources...)
	failedResult.Targets[0].Sources[0].ID = id(742)
	failedResult.Targets[0].Facts = append([]domain.GenerationFact(nil), result.Targets[0].Facts...)
	failedResult.Targets[0].Facts[0].ID = id(743)
	failedResult.Targets[0].Facts[0].Sources = append([]domain.GenerationFactSource(nil), result.Targets[0].Facts[0].Sources...)
	failedResult.Targets[0].Facts[0].Sources[0] = domain.GenerationFactSource{ID: id(744), SourceID: id(742)}
	failedResult.Targets[0].SourceFailures = append([]domain.GenerationSourceFailure(nil), result.Targets[0].SourceFailures...)
	failedResult.Targets[0].SourceFailures[0].ID = id(745)
	failedCompletion := usecase.CompleteGeneration{
		Store: NewGenerationCompletionStore(completionFaultDB{Pool: worker, mode: "insert"}), Clock: func() time.Time { return at.Add(3 * time.Second) },
	}
	if e = failedCompletion.Execute(ctx, *failedClaim, failedResult); e != domain.ErrGenerationCompletion ||
		scalar("SELECT status || ':' || (SELECT status FROM app.generation_jobs WHERE id=generation_job_id) FROM app.generation_attempts WHERE id=$1", failedClaim.AttemptID) != "failed:failed" ||
		scalar("SELECT count(*)::text FROM app.reports WHERE generation_attempt_id=$1", failedClaim.AttemptID) != "0" ||
		scalar("SELECT failure_type FROM app.generation_attempts WHERE id=$1", failedClaim.AttemptID) != "persistence_error" {
		t.Fatal("partial Report survived or persistence_error was not finalized")
	}
	stage("completion_failed")
	var wgSchedule sync.WaitGroup
	scheduleErrors := make([]error, 4)
	startSchedule := make(chan struct{})
	for i := range scheduleErrors {
		wgSchedule.Add(1)
		go func(i int) {
			defer wgSchedule.Done()
			<-startSchedule
			scheduleErrors[i] = scheduleRun.Execute(ctx, candidate)
		}(i)
	}
	close(startSchedule)
	wgSchedule.Wait()
	for _, scheduleErr := range scheduleErrors {
		if scheduleErr != nil {
			t.Fatal("same schedule minute could not be replayed")
		}
	}
	if count(matching) != "1" || scalar("SELECT id FROM app.generation_jobs WHERE collection_id=$1 AND scheduled_at=$2", matching.CollectionID, candidate) != scheduleJobID {
		t.Fatal("schedule replay duplicated or replaced the existing Job")
	}
	stage("same_slot")
	in = fixture(2)
	var wg sync.WaitGroup
	results := make([]*domain.EnqueuedGeneration, 8)
	errs := make([]error, 8)
	for i := range results {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			copy := in
			copy.JobID = id(600 + i)
			results[i], errs[i] = uc.Execute(ctx, copy)
		}(i)
	}
	wg.Wait()
	for i, v := range results {
		if errs[i] != nil || v == nil || v.JobID != results[0].JobID {
			t.Fatal("parallel slot duplicated")
		}
	}
	if count(in) != "1" {
		t.Fatal("multiple jobs in one slot")
	}
	stage("eligibility")
	in = fixture(3)
	for _, mutate := range []func(*domain.GenerationEnqueue){func(i *domain.GenerationEnqueue) { i.Version = "2" }, func(i *domain.GenerationEnqueue) { i.ScheduleID = id(999) }} {
		copy := in
		mutate(&copy)
		if save(copy) != nil || count(in) != "0" {
			t.Fatal("stale settings accepted")
		}
	}
	exec("UPDATE app.collections SET enabled=false WHERE id=$1", in.CollectionID)
	if save(in) != nil {
		t.Fatal("OFF collection accepted")
	}
	exec("UPDATE app.collections SET enabled=true WHERE id=$1", in.CollectionID)
	exec("DELETE FROM app.collection_schedules WHERE collection_id=$1", in.CollectionID)
	if save(in) != nil {
		t.Fatal("missing schedule accepted")
	}
	in = fixture(4)
	exec("UPDATE app.watch_targets SET name=repeat('x',201) WHERE collection_id=$1", in.CollectionID)
	if v, e := uc.Execute(ctx, in); e != domain.ErrGenerationEnqueue || v != nil || count(in) != "0" {
		t.Fatal("invalid snapshot saved a Job")
	}
	stage("rollback")
	in = fixture(5)
	fault := usecase.EnqueueGeneration{Store: NewGenerationEnqueueStore(enqueueFaultDB{scheduler, "insert"}), Clock: func() time.Time { return at }}
	if v, e := fault.Execute(ctx, in); e != domain.ErrGenerationEnqueue || v != nil || count(in) != "0" {
		t.Fatal("partial insert survived")
	}
	if save(in) == nil {
		t.Fatal("rollback retry failed")
	}
	in = fixture(6)
	in.JobID = results[0].JobID
	if v, e := uc.Execute(ctx, in); e != domain.ErrGenerationEnqueue || v != nil || count(in) != "0" {
		t.Fatal("ID collision accepted")
	}
	stage("ack")
	in = fixture(7)
	fault.Store = NewGenerationEnqueueStore(enqueueFaultDB{scheduler, "ack"})
	if v, e := fault.Execute(ctx, in); e != domain.ErrGenerationEnqueue || v != nil {
		t.Fatal("uncertain commit hidden")
	}
	if v = save(in); v == nil || !v.Recovered || v.JobID != in.JobID || count(in) != "1" {
		t.Fatal("uncertain commit not recovered")
	}
	// Hold the real owner lock, start an enqueue, then wait until PostgreSQL
	// reports its advisory wait. This tests a fresh read after a blocked lock.
	blocked := func(in domain.GenerationEnqueue, mutation string) {
		t.Helper()
		tx, e := admin.Begin(ctx)
		if e != nil {
			t.Fatal("lock begin failed")
		}
		defer tx.Rollback(context.Background())
		if _, e = tx.Exec(ctx, "SELECT pg_advisory_xact_lock(hashtextextended($1,18))", cfg.Owner); e != nil {
			t.Fatal("owner lock failed")
		}
		done := make(chan struct{})
		var out *domain.EnqueuedGeneration
		var err error
		go func() { defer close(done); out, err = uc.Execute(ctx, in) }()
		deadline := time.Now().Add(5 * time.Second)
		for scalar("SELECT count(*)::text FROM pg_stat_activity WHERE usename='watchbrief_scheduler' AND wait_event='advisory'") == "0" {
			if time.Now().After(deadline) {
				t.Fatal("enqueue did not wait for owner lock")
			}
			time.Sleep(10 * time.Millisecond)
		}
		if _, e = tx.Exec(ctx, mutation, in.CollectionID); e != nil || tx.Commit(ctx) != nil {
			t.Fatal("concurrent mutation failed")
		}
		select {
		case <-done:
		case <-ctx.Done():
			t.Fatal("blocked enqueue did not finish")
		}
		if err != nil || out != nil || count(in) != "0" {
			t.Fatal("stale settings survived owner lock")
		}
	}
	stage("update_first")
	blocked(fixture(8), "UPDATE app.collections SET version=version+1,enabled=false WHERE id=$1")
	stage("enqueue_first")
	in = fixture(9)
	if save(in) == nil {
		t.Fatal("save before delete failed")
	}
	deleteStore := NewUserStore(admin)
	if e := deleteStore.DeleteOwnedCollection(ctx, cfg.Owner, in.CollectionID, "00000000-0000-4000-8000-000000000001", [32]byte{}, domain.CollectionDeletion{Version: "1"}); e != domain.ErrCollectionHasActiveJobs {
		t.Fatal("active job allowed deletion")
	}
	stage("delete_first")
	in = fixture(10)
	blocked(in, "DELETE FROM app.collections WHERE id=$1")
	if save(in) != nil {
		t.Fatal("deleted collection recreated")
	}
	stage("permissions")
	for _, q := range []string{"SELECT password_hash FROM app.users", "SELECT token_hash FROM app.auth_sessions", "SELECT body_markdown FROM app.reports", "SELECT input_snapshot FROM app.generation_jobs", "UPDATE app.collections SET version=version WHERE false", "DELETE FROM app.collections WHERE false", "UPDATE app.generation_jobs SET status=status WHERE false", "DELETE FROM app.generation_jobs WHERE false", "UPDATE app.generation_attempts SET heartbeat_at=heartbeat_at WHERE false", "CREATE TABLE app.forbidden_scheduler(id text)", "SET ROLE watchbrief_api", "SET ROLE watchbrief_worker"} {
		tx, e := scheduler.Begin(ctx)
		if e != nil {
			t.Fatal("permission begin failed")
		}
		_, e = tx.Exec(ctx, q)
		tx.Rollback(ctx)
		var denied *pgconn.PgError
		if !errors.As(e, &denied) || denied.Code != "42501" {
			t.Fatal("least privilege failure")
		}
	}
	if scalar(historySQL, id(0), id(999)) != history {
		t.Fatal("existing history changed")
	}
	stage("complete")
}
