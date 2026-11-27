// Definición del contexto de autenticación y su hook de acceso.
// Se separa del Provider (auth-provider.tsx) para respetar la regla de
// Fast Refresh de exportar hooks/valores aparte de los componentes.

import { createContext, useContext } from 'react'
import type { AuthStatus, DesafioOtp, User } from '@/features/auth/types'

export interface AuthContextValue {
  user: User | null
  status: AuthStatus
  /**
   * Primer paso del login. Devuelve `null` si la sesión quedó abierta, o el
   * desafío si la cuenta requiere el código que llega al correo.
   */
  login: (email: string, password: string) => Promise<DesafioOtp | null>
  /** Segundo paso: valida el código y abre la sesión. */
  verificarOtp: (desafio: string, codigo: string) => Promise<void>
  /** Pide otro código; devuelve el desafío con los plazos actualizados. */
  reenviarOtp: (desafio: string) => Promise<DesafioOtp>
  logout: () => void
  /** Vuelve a leer el perfil desde la API (p. ej. tras editarlo). */
  refreshUser: () => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) {
    throw new Error('useAuth debe usarse dentro de <AuthProvider>')
  }
  return ctx
}
