export type Conversation = {
  id: string;
  title: string;
  created_at: string;
};

export type Source = {
  filename: string;
  page: number | null;
  marker?: number | null;
};

export type ChatMessage = {
  id: number | string;
  role: string;
  content: string;
  sources?: Source[] | null;
};

export type ShellContext = {
  reloadConversations: () => Promise<void>;
  openSidebar: () => void;
};
