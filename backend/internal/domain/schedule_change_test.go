package domain

import (
	"encoding/json"
	"os"
	"strings"
	"testing"
	"time"
)

func TestSharedCronContract(t *testing.T) {
	raw, err := os.ReadFile("../../../frontend/tests/fixtures/cron.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Expression string
		Valid      bool
	}
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	for _, tc := range cases {
		if got := ValidCron(tc.Expression); got != tc.Valid {
			t.Errorf("cron %q: got %v", tc.Expression, got)
		}
	}
}

func TestCronMatchesAtUsesJapanTime(t *testing.T) {
	got, err := CronMatchesAt("0 7 * * *", time.Date(2026, time.December, 7, 22, 0, 0, 0, time.UTC))
	if err != nil || !got {
		t.Fatalf("JST 07:00: got match=%t err=%v", got, err)
	}

	got, err = CronMatchesAt("0 7 * * *", time.Date(2026, time.December, 7, 21, 59, 0, 0, time.UTC))
	if err != nil || got {
		t.Fatalf("JST 06:59: got match=%t err=%v", got, err)
	}
}

func TestCronMatchesAtDayAndWeekdayRules(t *testing.T) {
	cases := []struct {
		name       string
		expression string
		at         time.Time
		want       bool
	}{
		{name: "restricted day matches", expression: "0 0 1 * 1", at: time.Date(2025, time.July, 1, 0, 0, 0, 0, tokyoLocation), want: true},
		{name: "restricted weekday matches", expression: "0 0 1 * 1", at: time.Date(2025, time.July, 7, 0, 0, 0, 0, tokyoLocation), want: true},
		{name: "both restricted but neither matches", expression: "0 0 1 * 1", at: time.Date(2025, time.July, 8, 0, 0, 0, 0, tokyoLocation), want: false},
		{name: "wildcard day requires weekday", expression: "0 0 * * 1", at: time.Date(2025, time.July, 7, 0, 0, 0, 0, tokyoLocation), want: true},
		{name: "wildcard day rejects other weekdays", expression: "0 0 * * 1", at: time.Date(2025, time.July, 8, 0, 0, 0, 0, tokyoLocation), want: false},
		{name: "stepped wildcard day and weekday both match", expression: "0 0 */2 * 1", at: time.Date(2025, time.July, 7, 0, 0, 0, 0, tokyoLocation), want: true},
		{name: "stepped wildcard day still requires weekday", expression: "0 0 */2 * 1", at: time.Date(2025, time.July, 14, 0, 0, 0, 0, tokyoLocation), want: false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := CronMatchesAt(tc.expression, tc.at)
			if err != nil || got != tc.want {
				t.Fatalf("got match=%t err=%v, want match=%t", got, err, tc.want)
			}
		})
	}
}

func TestCronMatchesAtStepsRangesAndLists(t *testing.T) {
	matchedAt := time.Date(2025, time.July, 8, 2, 30, 0, 0, tokyoLocation)
	cases := []struct {
		name       string
		expression string
		at         time.Time
		want       bool
	}{
		{name: "step and range", expression: "*/15 0-23/2 * * 1-5", at: matchedAt, want: true},
		{name: "minute outside step", expression: "*/15 0-23/2 * * 1-5", at: matchedAt.Add(time.Minute), want: false},
		{name: "hour outside step", expression: "*/15 0-23/2 * * 1-5", at: matchedAt.Add(time.Hour), want: false},
		{name: "list", expression: "30 2,4 * * 1-5", at: matchedAt, want: true},
		{name: "list excludes hour", expression: "30 2,4 * * 1-5", at: matchedAt.Add(time.Hour), want: false},
		{name: "month mismatch", expression: "30 2 * 1 *", at: matchedAt, want: false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := CronMatchesAt(tc.expression, tc.at)
			if err != nil || got != tc.want {
				t.Fatalf("got match=%t err=%v, want match=%t", got, err, tc.want)
			}
		})
	}
}

func TestCronMatchesAtTreatsSundayZeroAndSevenEqually(t *testing.T) {
	sunday := time.Date(2025, time.July, 6, 0, 0, 0, 0, tokyoLocation)
	for _, expression := range []string{"0 0 * * 0", "0 0 * * 7", "0 0 * * 0-7", "0 0 * * 0-7/7"} {
		got, err := CronMatchesAt(expression, sunday)
		if err != nil || !got {
			t.Errorf("%q: got match=%t err=%v", expression, got, err)
		}
	}
	got, err := CronMatchesAt("0 0 * * 7", sunday.Add(24*time.Hour))
	if err != nil || got {
		t.Fatalf("Monday must not match Sunday-only expression: got match=%t err=%v", got, err)
	}
}

func TestCronMatchesAtUsesJSTDateAndWeekdayForUTCInstant(t *testing.T) {
	// Tuesday 15:00 UTC is Wednesday 00:00 in Japan.
	at := time.Date(2025, time.July, 8, 15, 0, 0, 0, time.UTC)
	got, err := CronMatchesAt("0 0 * * 3", at)
	if err != nil || !got {
		t.Fatalf("JST Wednesday midnight: got match=%t err=%v", got, err)
	}
	got, err = CronMatchesAt("0 0 * * 2", at)
	if err != nil || got {
		t.Fatalf("UTC weekday must not be used: got match=%t err=%v", got, err)
	}
}

func TestCronMatchesAtReturnsFixedErrorForInvalidExpression(t *testing.T) {
	expression := "private invalid cron expression"
	got, err := CronMatchesAt(expression, time.Date(2025, time.July, 8, 2, 30, 0, 0, time.UTC))
	if got || err != ErrInvalidCronExpression || err.Error() != "invalid cron expression" {
		t.Fatalf("got match=%t err=%v", got, err)
	}
	if strings.Contains(err.Error(), expression) {
		t.Fatalf("error contains the expression: %v", err)
	}
}
