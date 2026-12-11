-- Items the service charge does not apply to (taxi, bottled water, delivery): no_service = true.
ALTER TABLE bill_items ADD COLUMN IF NOT EXISTS no_service BOOLEAN NOT NULL DEFAULT false;
