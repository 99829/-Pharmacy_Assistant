import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Route, Routes } from 'react-router'
import { AuthProvider, RequireAuth } from './auth'
import { ToastProvider } from './components/ui'
import { ErrorBoundary, NotFound } from './components/ErrorPages'
import Layout from './Layout'
import Customers from './pages/Customers'
import KnowledgeBase from './pages/KnowledgeBase'
import CustomerDetail from './pages/CustomerDetail'
import Login from './pages/Login'
import Orders from './pages/Orders'
import Settings from './pages/Settings'
import Simulator from './pages/Simulator'
import Stock from './pages/Stock'
import './index.css'

const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: 15_000, retry: 1 } } })

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ErrorBoundary>
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <BrowserRouter>
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route element={<RequireAuth><Layout /></RequireAuth>}>
                <Route index element={<Orders />} />
                <Route path="simulator" element={<Simulator />} />
                <Route path="stock" element={<Stock />} />
                <Route path="customers" element={<Customers />} />
                <Route path="customers/:id" element={<CustomerDetail />} />
                <Route path="knowledge" element={<KnowledgeBase />} />
                <Route path="settings" element={<Settings />} />
                <Route path="*" element={<NotFound />} />
              </Route>
            </Routes>
          </BrowserRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
    </ErrorBoundary>
  </StrictMode>,
)
