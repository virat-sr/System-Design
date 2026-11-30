/*
Go Learning — Part 1: Variables and the := operator

Python has ONE way to assign: x = 5
Go has TWO ways, and they mean different things.

Run: go run 01_variables_and_walrus.go
*/
package main

import "fmt"

func main() {
	// ============================================================
	// WAY 1: var — "declare a variable with an explicit type"
	// ============================================================

	var age int     // "I want a variable called age, it holds integers"
	age = 25        // Now assign a value to it

	var name string // "I want a variable called name, it holds strings"
	name = "Rahul"

	fmt.Println("var style:", name, age)

	// You CAN combine declaration + assignment with var:
	var city string = "Mumbai"
	fmt.Println("var with value:", city)

	// ============================================================
	// WAY 2: := — "create AND assign in one shot, figure out the type"
	// ============================================================

	// This is called "short variable declaration" (some call it walrus operator)
	country := "India"   // Go sees "India" → that's a string → country is string
	score := 42          // Go sees 42 → that's an int → score is int
	pi := 3.14           // Go sees 3.14 → that's a float64 → pi is float64
	active := true       // Go sees true → that's a bool → active is bool

	fmt.Println("walrus style:", country, score, pi, active)

	// ============================================================
	// THE RULE: := creates, = updates
	// ============================================================

	x := 5    // CREATE x, set to 5
	fmt.Println("x created:", x)

	x = 10    // UPDATE x to 10 (x already exists, so use =)
	fmt.Println("x updated:", x)

	// x := 20  // ERROR! x already exists. Can't use := again on same var.
	//           // Uncomment this line to see: "no new variables on left side of :="

	// ============================================================
	// WHY does Go have both?
	// ============================================================

	// Python:
	//   x = 5      ← is this creating x or updating x? You can't tell by looking.
	//              Python figures it out at runtime.
	//
	// Go:
	//   x := 5     ← DEFINITELY creating. I know this is a new variable.
	//   x = 5      ← DEFINITELY updating. x must exist already or compile error.
	//
	// This prevents a nasty bug:
	//
	//   Python:
	//     username = "admin"
	//     ... 100 lines later ...
	//     usernmae = "hacker"   ← typo! Python silently creates a NEW variable.
	//                              username is still "admin". Bug hides for months.
	//
	//   Go:
	//     username := "admin"
	//     usernmae = "hacker"   ← COMPILE ERROR. usernmae doesn't exist.
	//                              Go catches the typo instantly.

	// ============================================================
	// := with multiple return values
	// ============================================================

	// Many Go functions return TWO values: (result, error)
	// := is the natural way to catch both:

	// Pretend this is a function that might fail:
	result, err := divide(10, 3)
	fmt.Println("10 / 3 =", result, "error:", err)

	result2, err2 := divide(10, 0)
	fmt.Println("10 / 0 =", result2, "error:", err2)

	// ============================================================
	// SUMMARY
	// ============================================================
	//
	//   var x int     → declare type, assign later
	//   var x int = 5 → declare type + assign
	//   x := 5        → declare + assign, Go infers the type
	//   x = 10        → reassign (x must already exist)
	//
	//   Rule of thumb: use := almost everywhere inside functions.
	//   Use var only when you need to declare without assigning,
	//   or for package-level (global) variables.
}

func divide(a, b int) (int, error) {
	if b == 0 {
		return 0, fmt.Errorf("cannot divide by zero")
	}
	return a / b, nil
}
