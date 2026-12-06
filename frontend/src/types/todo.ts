export type Priority = "normal" | "important" | "urgent";
export interface Todo {
  id: string;
  title: string;
  priority: Priority;
  dueDate: string;
  done: boolean;
  seen: boolean;
  createdAt: string;
  sourceMessageId?: string;
}
export interface NewTodo {
  title: string;
  priority: Priority;
  dueDate: string;
  sourceMessageId?: string;
}
