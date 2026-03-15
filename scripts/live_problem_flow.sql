-- Demo workload to intentionally create problematic patterns for analysis.

DROP TABLE IF EXISTS public.orders;
CREATE TABLE public.orders (
    id bigserial PRIMARY KEY,
    customer_id bigint NOT NULL,
    status text NOT NULL,
    amount numeric(12,2) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO public.orders (customer_id, status, amount)
SELECT (random() * 5000)::bigint, 'created', (random() * 1000)::numeric(12,2)
FROM generate_series(1, 50000);

-- Slow-query pattern: repeated filter with no index on customer_id.
SELECT * FROM public.orders WHERE customer_id = 42;
SELECT * FROM public.orders WHERE customer_id = 42;

-- Schema/type error pattern.
-- This should raise: invalid input syntax for type bigint.
INSERT INTO public.orders (customer_id, status, amount) VALUES ('abc', 'bad', 10.50);

-- Optional: leave deadlock test for two-session script below.
