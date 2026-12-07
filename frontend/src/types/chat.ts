import type { ChatResponse } from "../api/client";
export type Page =
  | "chat"
  | "knowledge"
  | "products"
  | "tasks"
  | "compare"
  | "experiments";
export interface Message {
  id: string;
  role: "user" | "assistant";
  text: string;
  response?: ChatResponse;
  productTitle?: string;
  delivery?: "sending" | "sent" | "failed";
  error?: string;
}
