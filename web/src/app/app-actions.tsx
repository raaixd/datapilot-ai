import { createContext, useContext } from "react";

export interface AppActions {
  openPalette: () => void;
  openNewProject: () => void;
}

export const AppActionsContext = createContext<AppActions | null>(null);

export function useAppActions(): AppActions {
  const context = useContext(AppActionsContext);
  if (!context) throw new Error("useAppActions must be used inside the app shell");
  return context;
}
