// /src/app/ChristmasModeContext.tsx
import { createContext, useContext, useState } from "react";
import type { Dispatch, ReactNode, SetStateAction } from "react";

interface ChristmasModeContextValue {
  christmasMode: boolean;
  setChristmasMode: Dispatch<SetStateAction<boolean>>;
}

const ChristmasModeContext = createContext<ChristmasModeContextValue | undefined>(undefined);

export const ChristmasModeProvider = ({ children }: { children: ReactNode }) => {
  const [christmasMode, setChristmasMode] = useState(false);

  return (
    <ChristmasModeContext.Provider value={{ christmasMode, setChristmasMode }}>
      {children}
    </ChristmasModeContext.Provider>
  );
};

export const useChristmasMode = (): ChristmasModeContextValue => {
  const context = useContext(ChristmasModeContext);
  if (!context) {
    throw new Error("useChristmasMode must be used within a ChristmasModeProvider");
  }
  return context;
};