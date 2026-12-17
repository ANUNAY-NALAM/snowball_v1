import { useState } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import Header from "./components/Header.jsx";
import StockDrawer from "./components/StockDrawer.jsx";
import Today from "./pages/Today.jsx";
import Changes from "./pages/Changes.jsx";

export default function App() {
  // The selected stock lives here so both pages can open the same drawer.
  const [selected, setSelected] = useState(null);

  return (
    <>
      <Header />
      <main>
        <Routes>
          <Route path="/" element={<Today onSelect={setSelected} />} />
          <Route path="/changes" element={<Changes onSelect={setSelected} />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <StockDrawer stock={selected} onClose={() => setSelected(null)} />
    </>
  );
}
