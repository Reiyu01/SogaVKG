import { createContext, useContext, useEffect, useState } from 'react';
import { request } from './api';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    request('/auth/me').then((result) => setUser(result.user)).catch(() => setUser(null)).finally(() => setLoading(false));
  }, []);
  async function login(payload, registering = false) {
    const result = await request(registering ? '/auth/register' : '/auth/login', { method: 'POST', body: JSON.stringify(payload) });
    setUser(result.user);
    return result.user;
  }
  async function logout() { await request('/auth/logout', { method: 'POST' }); setUser(null); }
  return <AuthContext.Provider value={{ user, loading, login, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth() { return useContext(AuthContext); }
