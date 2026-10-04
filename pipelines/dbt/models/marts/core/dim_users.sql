-- One row per cardholder with card counts. PII is masked here.
-- The unmasked name and email live only in pii.pii_users.
select
    u.user_id,
    u.full_name_masked,
    u.email_masked,
    u.home_country,
    u.signup_date,
    count(c.card_id) as card_count,
    u.updated_at
from {{ ref('stg_users') }} as u
left join {{ ref('stg_cards') }} as c on u.user_id = c.user_id
group by u.user_id, u.full_name_masked, u.email_masked, u.home_country, u.signup_date, u.updated_at
