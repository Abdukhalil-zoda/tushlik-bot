-- How many people ate (payer included), if the payer said so in the JSON. NULL = old behaviour:
-- shared things are split among those who joined, and amounts are final only when the bill is closed.
ALTER TABLE bills ADD COLUMN people INT;
