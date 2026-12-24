# IRCUB Entity Relationship Diagram (ERD)

![IRCUB Entity Relationship Diagram](./erd_diagram.jpg)

## Interactive Mermaid Diagram

```mermaid
erDiagram
    AUTH_USER ||--o{ PAYER_USER : "links to"
    PAYER ||--o{ PAYER_USER : "accessible by"
    PAYER ||--o{ PAYER_DUPLICATE_REVIEW : "flagged for review"
    PAYER ||--o{ WATER_ACCOUNT : "owns"
    PAYER ||--o{ ASSESSMENT : "billed via"
    PAYER ||--o{ PAYMENT : "pays"

    REVENUE_TYPE ||--o{ ASSESSMENT : "classifies"
    REVENUE_TYPE ||--o{ PAYMENT : "classifies"
    REVENUE_TYPE ||--o{ REVENUE_TARGET : "has target"

    WATER_ACCOUNT ||--o{ METER_READING : "records"
    WATER_ACCOUNT ||--o{ ASSESSMENT : "water bills"
    BILLING_CYCLE ||--o{ ASSESSMENT : "generates"

    ASSESSMENT ||--o{ PAYMENT : "settled by"
    PAYMENT ||--o{ PAYMENT_STATUS_ATTEMPT : "status retries"
    PAYMENT ||--o{ PAYMENT_REVERSAL_REQUEST : "reversal workflow"
    PAYMENT ||--o{ CHANNEL_STATEMENT_ENTRY : "reconciled with"
    PAYMENT }o--o{ FMIS_JOURNAL_BATCH : "batched via payment_ids"

    CHANNEL_STATEMENT ||--o{ CHANNEL_STATEMENT_ENTRY : "contains"

    AUTH_USER ||--o{ AUDIT_EVENT : "performs"

    PAYER {
        bigint id PK
        string payer_type "INDIVIDUAL, BUSINESS"
        string full_name
        string tin "unique"
        string national_id
        string phone
        string email
    }
    WATER_ACCOUNT {
        bigint id PK
        string account_no "unique"
        string meter_no "unique"
        string tariff_class "DOMESTIC, COMMERCIAL, INSTITUTIONAL"
        string status
        bigint payer_id FK
    }
    METER_READING {
        bigint id PK
        bigint water_account_id FK
        date reading_date
        decimal reading_value
        string reading_type "ACTUAL, ROLLOVER, REPLACEMENT, ESTIMATED"
    }
    REVENUE_TYPE {
        string revenue_code PK
        string name
        string category "TAX, WATER"
        string gl_code
        boolean is_active
    }
    ASSESSMENT {
        bigint id PK
        string control_number "unique"
        bigint payer_id FK
        string revenue_code FK
        bigint water_account_id FK
        bigint billing_cycle_id FK
        decimal amount_due
        decimal arrears_amount
        string currency
        string status "OPEN, PART_PAID, PAID, ROLLED_OVER"
        boolean anomaly_flag
    }
    PAYMENT {
        bigint id PK
        bigint payer_id FK
        bigint assessment_id FK
        string revenue_code FK
        decimal amount
        string currency
        decimal exchange_rate_to_kes
        decimal base_amount_kes
        string channel "BANK, MOBILE_MONEY, CASH"
        string external_ref "unique"
        string status
        string fmis_status "PENDING, POSTED, FAILED, REVERSED"
    }
    FMIS_JOURNAL_BATCH {
        bigint id PK
        bigint reversed_batch_id FK "nullable self-ref for reversals"
        date batch_date
        decimal total_debits
        decimal total_credits
        json journal_lines
        json payment_ids
        string status "PENDING, POSTED, FAILED, REVERSED"
        string fmis_reference
        int attempts
    }
    AUDIT_EVENT {
        bigint id PK
        bigint actor_id FK
        string action
        string target_type
        string target_id
        json before_state
        json after_state
        datetime created_at
    }
```
