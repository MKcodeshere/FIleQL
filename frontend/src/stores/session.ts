import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { QueryResponse } from "@/lib/api";

interface SessionState {
  // Connection
  sessionId: string;
  isConnected: boolean;
  dialect: string;
  displayName: string;

  // LLM
  llmProvider: string;
  llmModel: string;
  llmApiKey: string;
  llmConfigured: boolean;

  // Metadata
  activeMetadataId: string;
  metadataLoaded: boolean;
  metadataApproved: boolean;

  // Chat history
  chatHistory: QueryResponse[];

  // Actions
  setConnection: (sessionId: string, dialect: string, displayName: string) => void;
  setSessionId: (sessionId: string) => void;
  clearConnection: () => void;
  setLLM: (provider: string, model: string, apiKey: string) => void;
  setActiveMetadata: (id: string) => void;
  setMetadataApproved: (approved: boolean) => void;
  addChatResponse: (response: QueryResponse) => void;
  clearChat: () => void;
}

export const useSession = create<SessionState>()(
  persist(
    (set) => ({
      sessionId: "",
      isConnected: false,
      dialect: "postgres",
      displayName: "",

      llmProvider: "",
      llmModel: "",
      llmApiKey: "",
      llmConfigured: false,

      activeMetadataId: "",
      metadataLoaded: false,
      metadataApproved: false,

      chatHistory: [],

      setConnection: (sessionId, dialect, displayName) =>
        set({ sessionId, isConnected: true, dialect, displayName, chatHistory: [] }),

      clearConnection: () =>
        set({ sessionId: "", isConnected: false, dialect: "postgres", displayName: "", chatHistory: [] }),

      setSessionId: (sessionId) => set({ sessionId }),

      setLLM: (provider, model, apiKey) =>
        set({ llmProvider: provider, llmModel: model, llmApiKey: apiKey, llmConfigured: true }),

      setActiveMetadata: (id) =>
        set((s) => ({
          activeMetadataId: id,
          metadataLoaded: true,
          metadataApproved: false,
          // Clear chat history when switching metadata sets
          chatHistory: s.activeMetadataId !== id ? [] : s.chatHistory,
        })),

      setMetadataApproved: (approved) =>
        set({ metadataApproved: approved }),

      addChatResponse: (response) =>
        set((s) => ({ chatHistory: [...s.chatHistory, response] })),

      clearChat: () => set({ chatHistory: [] }),
    }),
    {
      name: "fileql_session",
      version: 1,
    }
  )
);
