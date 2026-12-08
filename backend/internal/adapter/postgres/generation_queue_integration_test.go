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
	"github.com/smofktn/watchbrief/backend/internal/domain"
	"github.com/smofktn/watchbrief/backend/internal/usecase"
)

type queueFaultDB struct {
	pool *pgxpool.Pool
	mode string
}
type queueFaultTx struct {
	pgx.Tx
	mode string
}

func (d queueFaultDB) BeginTx(c context.Context, o pgx.TxOptions) (pgx.Tx, error) {
	tx, e := d.pool.BeginTx(c, o)
	if e != nil {
		return nil, e
	}
	return queueFaultTx{tx, d.mode}, nil
}
func (tx queueFaultTx) Exec(c context.Context, q string, a ...any) (pgconn.CommandTag, error) {
	if tx.mode == "insert" && strings.Contains(q, "-- name: CreateGenerationAttempt") {
		return tx.Tx.Exec(c, "SELECT 1/0")
	}
	return tx.Tx.Exec(c, q, a...)
}
func (tx queueFaultTx) Commit(c context.Context) error {
	e := tx.Tx.Commit(c)
	if e == nil && tx.mode == "ack" {
		return errors.New("private acknowledgement lost")
	}
	return e
}

func TestGenerationQueue(t *testing.T) {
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
		Admin   string `json:"admin_dsn"`
		Worker  string `json:"worker_dsn"`
		Owner   string `json:"owner_id"`
		Project string `json:"project"`
	}
	if json.Unmarshal(raw, &cfg) != nil || !strings.HasPrefix(cfg.Project, "watchbrief-verify-") || !domain.ValidIdentifier(cfg.Owner) {
		t.Fatal("invalid isolated configuration")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()
	stage := func(s string) { fmt.Println("queue_stage=" + s) }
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
	admin, worker := connect(cfg.Admin, "postgres"), connect(cfg.Worker, "watchbrief_worker")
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
	id := func(n int) string { return fmt.Sprintf("%026d", 124000+n) }
	at := time.Now().UTC().Truncate(time.Microsecond)
	historySQL := `SELECT json_build_object('jobs',(SELECT coalesce(json_agg(j ORDER BY id),'[]') FROM app.generation_jobs j WHERE id < $1 OR id > $2),'attempts',(SELECT coalesce(json_agg(a ORDER BY id),'[]') FROM app.generation_attempts a WHERE id < $1 OR id > $2),'reports',(SELECT coalesce(json_agg(r ORDER BY id),'[]') FROM app.reports r))::text`
	history := scalar(historySQL, id(0), id(999))
	collection := func(n int) {
		exec("INSERT INTO app.collections(id,user_id,name,enabled) VALUES($1,$2,'fictional queue collection',false)", id(n), cfg.Owner)
	}
	job := func(n, c int, s, q time.Time) {
		exec(`INSERT INTO app.generation_jobs(id,user_id,collection_id,collection_name,input_snapshot,scheduled_at,queued_at,status) VALUES($1,$2,$3,'fictional frozen queue name','{"schema_version":1,"fixture":"private immutable queue input","targets":[]}',$4,$5,'queued')`, id(n), cfg.Owner, id(c), s, q)
	}
	pair := func(c, j int) {
		collection(c)
		job(j, c, at.Add(-time.Duration(500-j)*time.Second), at.Add(-time.Minute))
		job(j+1, c, at.Add(-time.Duration(499-j)*time.Second), at.Add(-time.Minute))
	}
	uc := usecase.ClaimGeneration{Store: NewGenerationQueueStore(worker), Clock: func() time.Time { return at }}
	claim := func(n int) *domain.GenerationClaim {
		t.Helper()
		c, e := uc.Execute(ctx, id(n))
		if e != nil {
			t.Fatal("claim failed")
		}
		return c
	}
	status := func(n int) string { return scalar("SELECT status FROM app.generation_jobs WHERE id=$1", id(n)) }
	parallel := func(keys []int) []*domain.GenerationClaim {
		out := make([]*domain.GenerationClaim, len(keys))
		errs := make([]error, len(keys))
		var wg sync.WaitGroup
		for i, k := range keys {
			wg.Add(1)
			go func(i, k int) { defer wg.Done(); out[i], errs[i] = uc.Execute(ctx, id(k)) }(i, k)
		}
		wg.Wait()
		for _, e := range errs {
			if e != nil {
				t.Fatal("parallel claim failed")
			}
		}
		return out
	}
	stage("empty")
	if claim(500) != nil {
		t.Fatal("empty queue claimed")
	}
	pair(1, 101)
	pair(2, 111)
	pair(3, 121)
	collection(4)
	job(131, 4, at.Add(time.Hour), at.Add(-time.Minute))
	collection(5)
	job(141, 5, at.Add(-time.Minute), at.Add(time.Hour))
	immutableSQL := "SELECT jsonb_object_agg(id,to_jsonb(j)-'status')::text FROM app.generation_jobs j WHERE id BETWEEN $1 AND $2"
	before := scalar(immutableSQL, id(100), id(200))
	stage("same_id")
	out := parallel([]int{501, 501, 501, 501, 501, 501, 501, 501})
	for _, c := range out {
		if c == nil || c.JobID != id(101) || c.AttemptID != id(501) || !c.StartedAt.Equal(at) || c.CollectionName != "fictional frozen queue name" {
			t.Fatal("same ID recovery mismatch")
		}
	}
	if scalar("SELECT count(*)::text FROM app.generation_attempts WHERE id=$1", id(501)) != "1" || status(102) != "queued" {
		t.Fatal("duplicate attempt or Collection bypass")
	}
	stage("distinct")
	next := parallel([]int{502, 503, 504, 505, 506, 507, 508, 509})
	count := 0
	for _, c := range next {
		if c != nil {
			count++
			if c.JobID != id(111) && c.JobID != id(121) {
				t.Fatal("FIFO/Collection exclusion failed")
			}
		}
	}
	if count != 2 || claim(510) != nil || status(131) != "queued" || status(141) != "queued" || scalar(immutableSQL, id(100), id(200)) != before {
		t.Fatal("future/serialization/input invariant failed")
	}
	out[0].InputSnapshot[0] = 'x'
	c := claim(501)
	if c == nil || !c.Recovered || !json.Valid(c.InputSnapshot) {
		t.Fatal("snapshot recovery mutated")
	}
	stage("terminal")
	tx, e := admin.Begin(ctx)
	if e != nil {
		t.Fatal("completion begin failed")
	}
	defer tx.Rollback(context.Background())
	if _, e = tx.Exec(ctx, "UPDATE app.generation_attempts SET status='failed',finished_at=$2,failure_type='unexpected_error' WHERE id=$1", id(501), at.Add(time.Second)); e != nil {
		t.Fatal("completion fixture failed")
	}
	if _, e = tx.Exec(ctx, "UPDATE app.generation_jobs SET status='failed' WHERE id=$1", id(101)); e != nil || tx.Commit(ctx) != nil {
		t.Fatal("completion commit failed")
	}
	if _, e = uc.Execute(ctx, id(501)); e != domain.ErrGenerationClaimFinished {
		t.Fatal("terminal claim replayed")
	}
	if c = claim(511); c == nil || c.JobID != id(102) {
		t.Fatal("next queued Job not unblocked")
	}
	stage("rollback")
	collection(6)
	job(151, 6, at.Add(-time.Minute), at.Add(-time.Minute))
	fault := usecase.ClaimGeneration{Store: NewGenerationQueueStore(queueFaultDB{worker, "insert"}), Clock: func() time.Time { return at }}
	if _, e = fault.Execute(ctx, id(512)); e != domain.ErrGenerationQueue || status(151) != "queued" || scalar("SELECT count(*)::text FROM app.generation_attempts WHERE id=$1", id(512)) != "0" {
		t.Fatal("partial claim survived rollback")
	}
	if c = claim(512); c == nil || c.JobID != id(151) {
		t.Fatal("rollback retry failed")
	}
	stage("ack")
	collection(7)
	job(161, 7, at.Add(-time.Minute), at.Add(-time.Minute))
	fault.Store = NewGenerationQueueStore(queueFaultDB{worker, "ack"})
	if _, e = fault.Execute(ctx, id(513)); e != domain.ErrGenerationQueue {
		t.Fatal("unknown commit hidden")
	}
	if c = claim(513); c == nil || c.JobID != id(161) || !c.Recovered || !c.StartedAt.Equal(at) {
		t.Fatal("unknown commit not recovered")
	}
	stage("advisory")
	collection(8)
	job(171, 8, at.Add(-2*time.Minute), at.Add(-time.Minute))
	collection(9)
	job(181, 9, at.Add(-time.Minute), at.Add(-time.Minute))
	locked, e := admin.Begin(ctx)
	if e != nil {
		t.Fatal("lock begin failed")
	}
	defer locked.Rollback(context.Background())
	if _, e = locked.Exec(ctx, "SELECT pg_advisory_xact_lock(hashtextextended('generation-collection:'||$1::text,19))", id(8)); e != nil {
		t.Fatal("Collection lock failed")
	}
	if c = claim(514); c == nil || c.JobID != id(181) {
		t.Fatal("locked Collection blocked another")
	}
	locked.Rollback(ctx)
	if c = claim(515); c == nil || c.JobID != id(171) {
		t.Fatal("released Collection not claimed")
	}
	stage("row_lock")
	pair(10, 191)
	collection(11)
	job(201, 11, at.Add(-time.Minute), at.Add(-time.Minute))
	locked, e = admin.Begin(ctx)
	if e != nil {
		t.Fatal("row lock begin failed")
	}
	defer locked.Rollback(context.Background())
	var held string
	if locked.QueryRow(ctx, "SELECT id FROM app.generation_jobs WHERE id=$1 FOR UPDATE", id(191)).Scan(&held) != nil {
		t.Fatal("row lock failed")
	}
	if c = claim(516); c == nil || c.JobID != id(201) || status(192) != "queued" {
		t.Fatal("locked oldest Job bypassed")
	}
	locked.Rollback(ctx)
	if c = claim(517); c == nil || c.JobID != id(191) {
		t.Fatal("released oldest Job not claimed")
	}
	stage("future")
	future := usecase.ClaimGeneration{Store: NewGenerationQueueStore(worker), Clock: func() time.Time { return at.Add(2 * time.Hour) }}
	c, e = future.Execute(ctx, id(518))
	if e != nil || c == nil || c.JobID != id(141) {
		t.Fatal("future queued eligibility failed")
	}
	c, e = future.Execute(ctx, id(519))
	if e != nil || c == nil || c.JobID != id(131) {
		t.Fatal("future scheduled eligibility failed")
	}
	stage("permissions")
	for _, q := range []string{"SELECT password_hash FROM app.users", "SELECT token_hash FROM app.auth_sessions", "SELECT name FROM app.collections", "SELECT body_markdown FROM app.reports", "UPDATE app.collections SET version=version WHERE false", "UPDATE app.generation_jobs SET input_snapshot=input_snapshot WHERE false", "DELETE FROM app.generation_jobs WHERE false", "INSERT INTO app.generation_jobs(id) SELECT '00000000000000000000124999' WHERE false", "UPDATE app.generation_attempts SET heartbeat_at=heartbeat_at WHERE false", "DELETE FROM app.generation_attempts WHERE false", "CREATE TABLE app.verify_forbidden_worker(id text)", "SET ROLE watchbrief_api"} {
		tx, e := worker.Begin(ctx)
		if e != nil {
			t.Fatal("permission begin failed")
		}
		_, e = tx.Exec(ctx, q)
		var denied *pgconn.PgError
		if !errors.As(e, &denied) || denied.Code != "42501" {
			tx.Rollback(ctx)
			t.Fatal("least privilege failure")
		}
		tx.Rollback(ctx)
	}
	stage("history")
	if scalar(historySQL, id(0), id(999)) != history {
		t.Fatal("existing history changed")
	}
	fmt.Println("queue_stage=complete")
}
