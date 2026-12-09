// Package store implements the booking database layer using SQLite.
// This is the SECOND line of defense — the UNIQUE constraint on (show_id, seat_id)
// catches any double-booking that slips past Redis.
//
// Design Patterns:
//   - Repository:          Wraps DB access behind clean methods (ConfirmBooking,
//                           CancelBooking, IsBooked). Callers don't write SQL.
//   - Database Constraint:  UNIQUE(show_id, seat_id) is the safety net — even if
//                           Redis fails, the DB prevents double-booking.
//   - Unit of Work:        ConfirmBooking uses a transaction — booking + all seats
//                           commit together or not at all.
package store

import (
	"database/sql"
	"fmt"
	"strings"
	"time"

	_ "modernc.org/sqlite"
)

// DB wraps the SQLite connection for booking persistence.
type DB struct {
	conn *sql.DB
}

// New creates the SQLite database and tables.
func New(path string) (*DB, error) {
	conn, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, err
	}

	// Create tables
	_, err = conn.Exec(`
		CREATE TABLE IF NOT EXISTS bookings (
			id          TEXT PRIMARY KEY,
			user_id     TEXT NOT NULL,
			show_id     TEXT NOT NULL,
			total_amount REAL NOT NULL,
			status      TEXT NOT NULL DEFAULT 'CONFIRMED',
			payment_id  TEXT,
			created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
		);

		CREATE TABLE IF NOT EXISTS booking_seats (
			booking_id TEXT NOT NULL,
			show_id    TEXT NOT NULL,
			seat_id    TEXT NOT NULL,
			UNIQUE(show_id, seat_id),
			FOREIGN KEY (booking_id) REFERENCES bookings(id)
		);
	`)
	if err != nil {
		return nil, fmt.Errorf("create tables: %w", err)
	}

	return &DB{conn: conn}, nil
}

// ConfirmBooking inserts a booking and its seats into the DB.
// The UNIQUE(show_id, seat_id) constraint is the safety net —
// if two users somehow both pass the Redis check, the second INSERT fails here.
func (db *DB) ConfirmBooking(bookingID, userID, showID string, seatIDs []string, amount float64, paymentID string) error {
	tx, err := db.conn.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	// Insert booking
	_, err = tx.Exec(
		`INSERT INTO bookings (id, user_id, show_id, total_amount, status, payment_id) VALUES (?, ?, ?, ?, 'CONFIRMED', ?)`,
		bookingID, userID, showID, amount, paymentID,
	)
	if err != nil {
		return fmt.Errorf("insert booking: %w", err)
	}

	// Insert each seat — UNIQUE constraint fires here on double-booking
	for _, seatID := range seatIDs {
		_, err = tx.Exec(
			`INSERT INTO booking_seats (booking_id, show_id, seat_id) VALUES (?, ?, ?)`,
			bookingID, showID, seatID,
		)
		if err != nil {
			if strings.Contains(err.Error(), "UNIQUE constraint failed") {
				return fmt.Errorf("🛡️ DB SAFETY NET: seat %s in show %s already booked (UNIQUE constraint)", seatID, showID)
			}
			return fmt.Errorf("insert seat %s: %w", seatID, err)
		}
	}

	return tx.Commit()
}

// CancelBooking marks a booking as cancelled and removes its seat reservations.
func (db *DB) CancelBooking(bookingID string) error {
	tx, err := db.conn.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	_, err = tx.Exec(`UPDATE bookings SET status = 'CANCELLED' WHERE id = ?`, bookingID)
	if err != nil {
		return err
	}

	_, err = tx.Exec(`DELETE FROM booking_seats WHERE booking_id = ?`, bookingID)
	if err != nil {
		return err
	}

	return tx.Commit()
}

// IsBooked checks if a seat is confirmed in the DB (not just Redis-locked).
func (db *DB) IsBooked(showID, seatID string) (bool, string, error) {
	var bookingID string
	err := db.conn.QueryRow(
		`SELECT booking_id FROM booking_seats WHERE show_id = ? AND seat_id = ?`,
		showID, seatID,
	).Scan(&bookingID)
	if err == sql.ErrNoRows {
		return false, "", nil
	}
	if err != nil {
		return false, "", err
	}
	return true, bookingID, nil
}

// ListBookings returns all confirmed bookings for a show.
func (db *DB) ListBookings(showID string) ([]BookingRecord, error) {
	rows, err := db.conn.Query(`
		SELECT b.id, b.user_id, b.total_amount, b.status, b.created_at,
		       GROUP_CONCAT(bs.seat_id) as seats
		FROM bookings b
		JOIN booking_seats bs ON b.id = bs.booking_id
		WHERE b.show_id = ? AND b.status = 'CONFIRMED'
		GROUP BY b.id
	`, showID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var records []BookingRecord
	for rows.Next() {
		var r BookingRecord
		var seats string
		err := rows.Scan(&r.ID, &r.UserID, &r.Amount, &r.Status, &r.CreatedAt, &seats)
		if err != nil {
			return nil, err
		}
		r.SeatIDs = strings.Split(seats, ",")
		records = append(records, r)
	}
	return records, nil
}

// Reset clears all bookings (for demo reset).
func (db *DB) Reset() error {
	_, err := db.conn.Exec(`DELETE FROM booking_seats; DELETE FROM bookings;`)
	return err
}

// Close closes the database connection.
func (db *DB) Close() error {
	return db.conn.Close()
}

// BookingRecord is a read model for listing bookings.
type BookingRecord struct {
	ID        string
	UserID    string
	SeatIDs   []string
	Amount    float64
	Status    string
	CreatedAt time.Time
}
