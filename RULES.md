# System Rules

1. Use Decimal for ALL money and quantities. Never float. Money is rounded to paise with ROUND_HALF_UP.
2. Store stock quantities in base units (g, ml, piece). Convert only at the edges (forms, reports).
3. Never store or overwrite a stock balance. Balance is always the SUM of the StockMovement ledger.
4. Stock is real-time: the moment a movement is posted, every screen and check reflects it. No cached stock numbers.
5. Stock checks that lead to approval, dispatch or issue must lock rows (select_for_update inside transaction.atomic) so two users cannot use the same stock.
6. Views contain no business logic. They call service functions that run inside transaction.atomic().
7. Posted invoices, purchases and production runs are never deleted. Corrections use credit notes or reversing movements. Every edit is written to AuditLog with user and time.
8. Every stock movement stores its source document (type and id).
9. Each feature ships with pytest tests, including a test that adding stock changes the balance immediately.
10. UI is mobile-first and fully responsive (390px phone, 768px tablet, 1280px desktop).
11. Commit after every feature with a clear message.
