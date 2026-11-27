// Capa de acceso a la API de autenticación. Encapsula los endpoints y el
// almacenamiento de tokens para que el resto de la app no conozca esos detalles.

import { config } from '@/lib/config'
import { apiFetch, refreshSession } from '@/lib/http/client'
import { setDeviceId } from '@/lib/http/device'
import { tokenStore } from '@/lib/http/tokens'
import type {
  AuthTokens,
  DesafioOtp,
  LoginResponse,
  RecuperacionSolicitada,
  User,
} from '@/features/auth/types'

/** Resultado del primer paso: ya hay sesión, o falta el código del correo. */
export type LoginResult =
  | { estado: 'listo'; user: User }
  | { estado: 'otp'; desafio: DesafioOtp }

/** Guarda los tokens de un acceso completo y devuelve el perfil. */
async function abrirSesion(tokens: AuthTokens): Promise<User> {
  tokenStore.setAccess(tokens.access)
  tokenStore.setRefresh(tokens.refresh)
  // El backend confirma con qué dispositivo quedó atada la sesión.
  setDeviceId(tokens.device_id)
  return authApi.me()
}

export const authApi = {
  /**
   * Primer paso: email + contraseña. Si la cuenta requiere segundo factor, el
   * backend no entrega tokens: manda un código al correo y devuelve el desafío.
   */
  async login(email: string, password: string): Promise<LoginResult> {
    const respuesta = await apiFetch<LoginResponse>(config.endpoints.login, {
      method: 'POST',
      auth: false,
      body: JSON.stringify({ email, password }),
    })
    if ('otp_requerido' in respuesta) return { estado: 'otp', desafio: respuesta }
    return { estado: 'listo', user: await abrirSesion(respuesta) }
  },

  /** Segundo paso: valida el código del correo y abre la sesión. */
  async verificarOtp(desafio: string, codigo: string): Promise<User> {
    const tokens = await apiFetch<AuthTokens>(config.endpoints.otpVerificar, {
      method: 'POST',
      auth: false,
      body: JSON.stringify({ desafio, codigo }),
    })
    return abrirSesion(tokens)
  },

  /** Pide otro código para el mismo inicio de sesión (el anterior deja de valer). */
  reenviarOtp: (desafio: string): Promise<DesafioOtp> =>
    apiFetch<DesafioOtp>(config.endpoints.otpReenviar, {
      method: 'POST',
      auth: false,
      body: JSON.stringify({ desafio }),
    }),

  /**
   * Olvidé mi contraseña, paso 1: si el correo está registrado le llega un
   * código. La respuesta es igual exista o no (llamarla otra vez = reenviar).
   */
  recuperarSolicitar: (email: string): Promise<RecuperacionSolicitada> =>
    apiFetch<RecuperacionSolicitada>(config.endpoints.recuperarSolicitar, {
      method: 'POST',
      auth: false,
      body: JSON.stringify({ email }),
    }),

  /** Paso 2: código + contraseña nueva. No abre sesión: luego se entra normal. */
  recuperarConfirmar: (
    email: string,
    codigo: string,
    password: string,
  ): Promise<{ detail: string }> =>
    apiFetch<{ detail: string }>(config.endpoints.recuperarConfirmar, {
      method: 'POST',
      auth: false,
      body: JSON.stringify({ email, codigo, password }),
    }),

  /** Perfil del usuario autenticado. */
  me: (): Promise<User> => apiFetch<User>(config.endpoints.me),

  /**
   * Restaura la sesión al arrancar la app: si hay refresh token guardado,
   * obtiene un access nuevo y devuelve el perfil. Null si no hay sesión válida.
   */
  async restore(): Promise<User | null> {
    if (!tokenStore.getRefresh()) return null
    const ok = await refreshSession()
    if (!ok) return null
    try {
      return await authApi.me()
    } catch {
      tokenStore.clear()
      return null
    }
  },

  /**
   * Descarta la sesión SOLO en el cliente, sin llamar al backend.
   * Se usa cuando es el servidor quien la dio por terminada (la cerró un
   * administrador, caducó, o la cuenta se abrió en otro dispositivo): pedirle
   * un logout con tokens que ya rechazó no aporta nada.
   */
  discard(): void {
    tokenStore.clear()
  },

  /**
   * Cierra la sesión. Best-effort: pide al backend revocar los tokens del
   * usuario (logout real server-side) y, pase lo que pase, los descarta
   * localmente. No lanza: el cierre local nunca debe fallar por la red.
   */
  async logout(): Promise<void> {
    try {
      await apiFetch<void>(config.endpoints.logout, { method: 'POST' })
    } catch {
      // El servidor pudo estar caído o el token vencido: da igual, limpiamos.
    } finally {
      tokenStore.clear()
    }
  },
}
