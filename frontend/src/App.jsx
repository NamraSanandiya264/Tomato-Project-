import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext.jsx';
import { CartProvider } from './context/CartContext.jsx';
import ProtectedRoute from './components/ProtectedRoute.jsx';
import LoginPage from './pages/LoginPage.jsx';
import SignupPage from './pages/SignupPage.jsx';
import HomePage from './pages/customer/HomePage.jsx';
import RestaurantMenuPage from './pages/customer/RestaurantMenuPage.jsx';
import CheckoutPage from './pages/customer/CheckoutPage.jsx';
import OrdersPage from './pages/customer/OrdersPage.jsx';
import OrderTrackingPage from './pages/customer/OrderTrackingPage.jsx';
import RiderDashboardPage from './pages/rider/RiderDashboardPage.jsx';
import RestaurantDashboardPage from './pages/restaurant/RestaurantDashboardPage.jsx';
import DemoConsolePage from './pages/DemoConsolePage.jsx';

export default function App() {
  return (
    <AuthProvider>
      <CartProvider>
        <BrowserRouter>
          <Routes>
            {/* Public Auth & Discovery */}
            <Route path="/login" element={<LoginPage />} />
            <Route path="/signup" element={<SignupPage />} />
            <Route path="/" element={<HomePage />} />
            <Route path="/restaurants/:id" element={<RestaurantMenuPage />} />

            {/* Customer Protected Routes */}
            <Route
              path="/checkout"
              element={
                <ProtectedRoute allowedRoles={['customer']}>
                  <CheckoutPage />
                </ProtectedRoute>
              }
            />
            <Route
              path="/orders"
              element={
                <ProtectedRoute allowedRoles={['customer']}>
                  <OrdersPage />
                </ProtectedRoute>
              }
            />
            <Route
              path="/orders/:id"
              element={
                <ProtectedRoute allowedRoles={['customer', 'admin']}>
                  <OrderTrackingPage />
                </ProtectedRoute>
              }
            />

            {/* Rider Partner Portal */}
            <Route
              path="/rider/*"
              element={
                <ProtectedRoute allowedRoles={['rider']}>
                  <RiderDashboardPage />
                </ProtectedRoute>
              }
            />

            {/* Restaurant Kitchen Portal */}
            <Route
              path="/restaurant/*"
              element={
                <ProtectedRoute allowedRoles={['restaurant']}>
                  <RestaurantDashboardPage />
                </ProtectedRoute>
              }
            />

            {/* Legacy 3-Column Single-Screen Demo Console */}
            <Route path="/console" element={<DemoConsolePage />} />

            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </CartProvider>
    </AuthProvider>
  );
}
