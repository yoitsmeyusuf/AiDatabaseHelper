BEGIN;
UPDATE public.orders SET status = 'B1' WHERE id = 2;
SELECT pg_sleep(5);
UPDATE public.orders SET status = 'B2' WHERE id = 1;
COMMIT;
