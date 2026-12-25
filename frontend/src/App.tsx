import React from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { BackendStatusProvider } from './context/BackendStatusContext';
import { Navbar } from './components/Navbar';
import { OfflineBanner } from './components/OfflineBanner';
import { Sidebar } from './components/Sidebar';
import { Dashboard } from './pages/Dashboard';
import { Analysis } from './pages/Analysis';
import { History } from './pages/History';
import { Reports } from './pages/Reports';
import { Settings } from './pages/Settings';

export const App: React.FC = () => {
  return (
    <BackendStatusProvider>
      <BrowserRouter>
        <div className="relative flex flex-col min-h-screen bg-[#09090b] text-zinc-100 antialiased selection:bg-sky-500/30 selection:text-sky-100 bg-forensic-grid overflow-x-hidden">
          <Navbar />
          <OfflineBanner />
          <div className="flex flex-1 overflow-hidden">
            <Sidebar />
            <main className="flex-1 overflow-y-auto px-4 py-6 sm:px-7 sm:py-8 lg:px-10 max-w-[1440px] mx-auto w-full">
              <Routes>
                <Route path="/" element={<Dashboard />} />
                <Route path="/analyze" element={<Analysis />} />
                <Route path="/history" element={<History />} />
                <Route path="/reports" element={<Reports />} />
                <Route path="/settings" element={<Settings />} />
              </Routes>
            </main>
          </div>
        </div>
      </BrowserRouter>
    </BackendStatusProvider>
  );
};

export default App;
