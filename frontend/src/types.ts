export interface User { id: string; full_name: string; email: string }
export interface Workspace {
  id: string; name: string; country: string; currency: string; timezone: string;
  description: string; created_at: string; role: string | null;
  daily_summary_enabled: boolean; weekly_report_enabled: boolean;
}
export interface Variant {
  id?: string; sku?: string | null; color: string | null; size: string | null;
  stock_quantity: number; price_override?: string | null;
}
export interface Product {
  id: string; name: string; description: string; category: string; price: string; currency: string;
  image_urls: string[]; tags: string[]; status: "draft" | "approved" | "archived"; source: string;
  variants: Variant[]; missing_fields: string[]; total_stock: number; created_at: string;
}
export interface Assistant {
  id: string; name: string; purpose: string; instructions: string; status: string; tone: string;
  greeting_message: string; fallback_message: string; business_policies: string;
  auto_reply_enabled: boolean; handover_keywords: string[];
}
export interface Channel {
  id: string; type: string; name: string; status: string; is_mock: boolean; created_at: string;
  public_token: string | null; allowed_origins: string[]; embed_snippet: string | null; demo_url: string | null;
  external_id: string | null; display_phone_number: string | null; business_account_id: string | null;
}
export interface Contact { id: string; name: string; email: string | null; phone: string | null }
export interface Message {
  id: string; conversation_id: string; message_type: "incoming" | "outgoing" | "activity";
  sender_type: "contact" | "agent" | "ai" | "system"; content: string; is_private: boolean;
  meta: { intent?: string; product_ids?: string[]; facts?: string[] }; created_at: string;
  delivery_status: "sent" | "delivered" | "read" | "played" | "failed" | null; delivery_error: string | null;
}
export interface Conversation {
  id: string; channel: Channel; contact: Contact; status: string; handled_by: "ai" | "human";
  needs_human: boolean; handover_reason: string | null; ai_intent: string | null;
  assignee_id: string | null; assignee: { id: string; full_name: string } | null;
  last_message_at: string; created_at: string; last_message_preview: string | null;
}
export interface ConversationDetail extends Conversation {
  messages: Message[];
  reply_window: { applies: boolean; open: boolean; expires_at: string | null } | null;
}
export interface SimulateResult { conversation: ConversationDetail; ai_reply: Message | null }
export interface Notification {
  id: string; type: string; title: string; body: string; conversation_id: string | null; read: boolean; created_at: string;
}
export interface Insights {
  period_days: number;
  conversations: { total: number; resolved: number; needs_human: number; handled_by_ai: number };
  messages: { from_customers: number; ai_replies: number; agent_replies: number };
  avg_first_response_seconds: number | null;
  top_requested_products: { product_id: string; name: string; count: number }[];
  out_of_stock_demand: { product_id: string; name: string; count: number }[];
  unmatched_requests: { text: string; at: string }[];
  intents: { intent: string; count: number }[];
}
export interface Member {
  id: string; user_id: string; full_name: string; email: string; role: "owner" | "admin" | "member";
  joined_at: string; is_you: boolean;
}
export interface Invitation {
  id: string; email: string; role: string; invited_by: string | null; created_at: string; expires_at: string;
  invite_url: string | null;
}
export interface InvitationPreview { workspace_name: string; invited_by: string | null; email: string; role: string; expires_at: string }
export interface DailySummary {
  period: "day" | "week"; day: string; end_day: string;
  timezone: string; snapshot: boolean; partial?: boolean; generated_at?: string;
  new_conversations: number; customer_messages: number; ai_replies: number; team_replies: number;
  handovers: number; ai_only_conversations: number; ai_only_rate: number | null;
  avg_first_response_seconds: number | null; previous_period_new_conversations: number;
  daily_breakdown?: { day: string; new_conversations: number }[]; busiest_day?: string | null;
  top_requested_products: { name: string; count: number }[];
  out_of_stock_demand: { name: string; count: number }[];
  unmatched_requests: string[]; waiting_for_human_now?: number; highlights: string[];
}
export interface Integrations {
  whatsapp: { enabled: boolean; configured: boolean; webhook_url: string; allowed_phone_number_ids: string[]; graph_version: string };
}
export interface WaTemplate {
  id: string; channel_id: string; name: string; language: string; category: string; status: string;
  parameter_format: string; header_text: string | null; body_text: string; footer_text: string | null;
  parameters: { part: "header" | "body"; key: string; example: string }[];
  supported: boolean; unsupported_reason: string | null; synced_at: string; sendable: boolean; not_sendable_reason: string | null;
}
export interface Suggestion {
  id: string; product_id: string; product_name: string; field: "category" | "tags" | "description";
  current: string | string[] | null; value: string | string[]; reason: string;
  source: "rules" | "customer_requests" | "llm"; status: string;
}
