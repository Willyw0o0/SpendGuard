-- Business rule: the user on a transaction owns the card that was charged.
select t.transaction_id, t.user_id, c.user_id as card_owner
from {{ ref('stg_transactions') }} as t
inner join {{ ref('stg_cards') }} as c on t.card_id = c.card_id
where t.user_id <> c.user_id
