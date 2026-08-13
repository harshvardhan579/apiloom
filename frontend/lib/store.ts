import { create } from "zustand";

interface StudioStore {
  promptDraft: string;
  selectedStepId: string | null;
  sidebarOpen: boolean;
  setPromptDraft: (value: string) => void;
  selectStep: (id: string | null) => void;
  setSidebarOpen: (open: boolean) => void;
}

export const useStudioStore = create<StudioStore>((set) => ({
  promptDraft: "",
  selectedStepId: null,
  sidebarOpen: false,
  setPromptDraft: (promptDraft) => set({ promptDraft }),
  selectStep: (selectedStepId) => set({ selectedStepId }),
  setSidebarOpen: (sidebarOpen) => set({ sidebarOpen }),
}));
