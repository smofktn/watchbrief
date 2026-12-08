package domain

import (
	"errors"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// ScheduleChange is explicit: nil ID adds, an ID edits; omission never deletes.
type ScheduleChange struct {
	ID             *string `json:"id"`
	CronExpression string  `json:"cron_expression"`
}

var (
	cronAtom      = regexp.MustCompile(`^(\*|[0-9]+(?:-[0-9]+)?)(?:/([0-9]+))?$`)
	tokyoLocation = time.FixedZone("Asia/Tokyo", 9*60*60)
)

// ErrInvalidCronExpression indicates an expression outside the stored schedule grammar.
var ErrInvalidCronExpression = errors.New("invalid cron expression")

type cronTerm struct {
	start int
	end   int
	step  int
}

type cronField []cronTerm

type parsedCron struct {
	fields       [5]cronField
	dayWildcard  bool
	weekWildcard bool
}

// ValidCron validates only the documented five-field numeric grammar.
func ValidCron(value string) bool {
	_, err := parseCron(value)
	return err == nil
}

// CronMatchesAt reports whether the cron fields match at in Asia/Tokyo.
// Seconds and nanoseconds are ignored; the caller chooses the candidate minute.
func CronMatchesAt(expression string, at time.Time) (bool, error) {
	cron, err := parseCron(expression)
	if err != nil {
		return false, ErrInvalidCronExpression
	}

	local := at.In(tokyoLocation)
	values := [5]int{local.Minute(), local.Hour(), local.Day(), int(local.Month()), int(local.Weekday())}
	for _, i := range []int{0, 1, 3} {
		if !cron.fields[i].matches(values[i], false) {
			return false, nil
		}
	}

	dayMatches := cron.fields[2].matches(values[2], false)
	weekMatches := cron.fields[4].matches(values[4], true)
	if cron.dayWildcard || cron.weekWildcard {
		return dayMatches && weekMatches, nil
	}
	return dayMatches || weekMatches, nil
}

func parseCron(value string) (parsedCron, error) {
	if len(value) == 0 || len(value) > 256 {
		return parsedCron{}, ErrInvalidCronExpression
	}
	for _, c := range value {
		if !(c == ' ' || c == '\t' || c == '*' || c == ',' || c == '-' || c == '/' || c >= '0' && c <= '9') {
			return parsedCron{}, ErrInvalidCronExpression
		}
	}

	fields := strings.Fields(value)
	if len(fields) != 5 {
		return parsedCron{}, ErrInvalidCronExpression
	}

	parsed := parsedCron{
		dayWildcard:  strings.HasPrefix(fields[2], "*"),
		weekWildcard: strings.HasPrefix(fields[4], "*"),
	}
	bounds := [][2]int{{0, 59}, {0, 23}, {1, 31}, {1, 12}, {0, 7}}
	for i, field := range fields {
		lo, hi := bounds[i][0], bounds[i][1]
		for _, atom := range strings.Split(field, ",") {
			parts := cronAtom.FindStringSubmatch(atom)
			if parts == nil {
				return parsedCron{}, ErrInvalidCronExpression
			}

			base := parts[1]
			step := 1
			if parts[2] != "" {
				parsedStep, err := cronNumber(parts[2])
				if err != nil || parsedStep < 1 || parsedStep > hi || base != "*" && !strings.Contains(base, "-") {
					return parsedCron{}, ErrInvalidCronExpression
				}
				step = parsedStep
			}

			start, end := lo, hi
			if base != "*" {
				ends := strings.Split(base, "-")
				parsedStart, err := cronNumber(ends[0])
				if err != nil || parsedStart < lo || parsedStart > hi {
					return parsedCron{}, ErrInvalidCronExpression
				}
				start, end = parsedStart, parsedStart
				if len(ends) == 2 {
					parsedEnd, err := cronNumber(ends[1])
					if err != nil || parsedEnd < start || parsedEnd > hi {
						return parsedCron{}, ErrInvalidCronExpression
					}
					end = parsedEnd
				}
			}
			parsed.fields[i] = append(parsed.fields[i], cronTerm{start: start, end: end, step: step})
		}
	}
	return parsed, nil
}

func (field cronField) matches(value int, weekday bool) bool {
	for _, term := range field {
		for candidate := term.start; candidate <= term.end; candidate += term.step {
			matched := candidate
			if weekday && matched == 7 {
				matched = 0
			}
			if matched == value {
				return true
			}
		}
	}
	return false
}

func cronNumber(s string) (int, error) {
	s = strings.TrimLeft(s, "0")
	if s == "" {
		return 0, nil
	}
	return strconv.Atoi(s)
}
