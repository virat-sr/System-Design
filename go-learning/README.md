# Go Learning

Go language fundamentals through annotated, runnable examples with Python comparisons.

## Run

```bash
# Variables: var vs := (short declaration), type inference, multiple returns
cd go-learning/01_variables
go run 01_variables_and_walrus.go

# Goroutines: WaitGroup, closure bug, the fix, real-world pattern
cd go-learning/02_goroutines
go run 02_goroutines.go
```

## What Each Covers

| File | Topics |
|------|--------|
| `01_variables_and_walrus.go` | `var` vs `:=`, why Go has both (typo prevention vs Python's silent variable creation), multiple return values, type inference |
| `02_goroutines.go` | 6 examples: basic goroutine, why waiting matters, `sync.WaitGroup`, the closure bug (all goroutines see last loop value), the fix (pass as argument), real-world pattern from Snowflake stress test |

## No Dependencies

Stdlib only. Each folder is its own Go module.
