BEGIN;
UPDATE public.orders SET status = 'A1' WHERE id = 1;
SELECT pg_sleep(5);
UPDATE public.orders SET status = 'A2' WHERE id = 2;
COMMIT;
