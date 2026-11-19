// GraphQL documents used by the review queue.
// Field names are camelCase because strawberry converts the Python snake_case.
// The queue asks for exactly the fields it shows, plus the merchant name and
// card last 4 in the same request. That nesting is why this page uses GraphQL.

export const REVIEW_QUEUE = `
  query ReviewQueue($filter: TransactionFilterInput, $limit: Int!) {
    transactions(filter: $filter, limit: $limit) {
      total
      items {
        transactionId
        amount
        currency
        category
        country
        device
        occurredAt
        queuedAt
        reviewReasons
        fraudScore
        modelAlert
        scoreReasons
        merchant { name }
        card { cardLast4 cardType }
      }
    }
  }
`;

export const REVIEW_TRANSACTION = `
  mutation Review($id: UUID!, $decision: String!, $note: String) {
    reviewTransaction(transactionId: $id, decision: $decision, note: $note) {
      transactionId
      reviewStatus
    }
  }
`;

export interface QueueItem {
  transactionId: string;
  amount: string;
  currency: string;
  category: string;
  country: string;
  device: string;
  occurredAt: string;
  queuedAt: string | null;
  reviewReasons: string[];
  fraudScore: string | null;
  modelAlert: boolean | null;
  scoreReasons: string[] | null;
  merchant: { name: string } | null;
  card: { cardLast4: string; cardType: string } | null;
}

export interface ReviewQueueData {
  transactions: { total: number; items: QueueItem[] };
}

export interface ReviewResult {
  reviewTransaction: { transactionId: string; reviewStatus: string } | null;
}
