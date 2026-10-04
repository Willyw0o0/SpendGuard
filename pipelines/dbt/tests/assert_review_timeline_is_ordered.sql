-- Business rule: a review decision comes after the transaction entered the queue,
-- and only queued transactions can have a decision.
select transaction_id, queued_at, reviewed_at, review_status
from {{ ref('stg_transactions') }}
where (reviewed_at is not null and queued_at is null)
   or (reviewed_at < queued_at)
   or (review_status in ('approved', 'flagged') and reviewed_at is null)
