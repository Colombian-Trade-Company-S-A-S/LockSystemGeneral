// "¿Olvidaste tu contraseña?" dentro de la tarjeta del login.
//
// Dos pasos: (1) el correo, al que llega un código de 6 dígitos; (2) el código
// junto con la contraseña nueva. El backend responde lo mismo exista o no la
// cuenta, así que esta pantalla nunca dice "ese correo no existe": solo "si
// está registrado, te llegó un código". Al terminar vuelve al login, donde se
// entra con la clave nueva (y el código de verificación de siempre).

import { useEffect, useState } from 'react'
import { ArrowLeft, CircleAlert, KeyRound, Loader2, Mail, MailCheck } from 'lucide-react'
import { authApi } from '@/features/auth/api/auth.api'
import type { OtpErrorData } from '@/features/auth/types'
import { ApiError } from '@/lib/http/errors'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PasswordInput } from '@/components/ui/password-input'

interface Props {
  /** Correo que ya venía escrito en el login, para no repetirlo. */
  emailInicial: string
  /** Volver al login; con `mensaje` si la contraseña se cambió. */
  onVolver: (email: string, mensaje?: string) => void
}

/** Mensaje legible de un error del backend en estos dos pasos. */
function mensajeDe(err: unknown, porDefecto: string): string {
  if (err instanceof ApiError) {
    const data = err.data as Partial<OtpErrorData> | undefined
    if (data?.detail) return data.detail
    if ([429, 503].includes(err.status)) return err.message
  }
  return porDefecto
}

/** Errores de la política de contraseñas ({"password": [...]}) si vienen. */
function erroresDeClave(err: unknown): string[] {
  if (!(err instanceof ApiError) || err.status !== 400) return []
  const lista = (err.data as { password?: unknown } | undefined)?.password
  return Array.isArray(lista) ? lista.map(String) : []
}

export function RecuperarClave({ emailInicial, onVolver }: Props) {
  const [paso, setPaso] = useState<'pedir' | 'confirmar'>('pedir')
  const [email, setEmail] = useState(emailInicial)
  const [codigo, setCodigo] = useState('')
  const [digitos, setDigitos] = useState(6)
  const [password, setPassword] = useState('')
  const [confirmacion, setConfirmacion] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [erroresClave, setErroresClave] = useState<string[]>([])
  const [aviso, setAviso] = useState<string | null>(null)
  const [enviando, setEnviando] = useState(false)
  const [reenvioEn, setReenvioEn] = useState(0)

  useEffect(() => {
    if (reenvioEn <= 0) return
    const t = window.setTimeout(() => setReenvioEn((s) => s - 1), 1000)
    return () => window.clearTimeout(t)
  }, [reenvioEn])

  async function pedirCodigo() {
    setError(null)
    setEnviando(true)
    try {
      const r = await authApi.recuperarSolicitar(email.trim())
      setDigitos(r.digitos)
      setReenvioEn(r.reenvio_en)
      setAviso(r.detail)
      setPaso('confirmar')
    } catch (err) {
      setError(mensajeDe(err, 'No fue posible enviar el código. Intenta de nuevo.'))
    } finally {
      setEnviando(false)
    }
  }

  function onSubmitCorreo(e: React.FormEvent) {
    e.preventDefault()
    if (!email.trim()) {
      setError('Escribe el correo con el que entras a Locking System.')
      return
    }
    void pedirCodigo()
  }

  async function onSubmitClave(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    setErroresClave([])
    if (codigo.length !== digitos) {
      setError(`El código tiene ${digitos} dígitos.`)
      return
    }
    if (password !== confirmacion) {
      setError('Las contraseñas no coinciden.')
      return
    }
    setEnviando(true)
    try {
      const r = await authApi.recuperarConfirmar(email.trim(), codigo, password)
      onVolver(email.trim(), r.detail)
    } catch (err) {
      const deClave = erroresDeClave(err)
      if (deClave.length) {
        setErroresClave(deClave)
      } else {
        setError(mensajeDe(err, 'No fue posible cambiar la contraseña. Intenta de nuevo.'))
        setCodigo('')
      }
    } finally {
      setEnviando(false)
    }
  }

  const alertas = (
    <>
      {aviso && !error && erroresClave.length === 0 && (
        <Alert>
          <MailCheck />
          <AlertDescription>{aviso}</AlertDescription>
        </Alert>
      )}
      {error && (
        <Alert variant="destructive">
          <CircleAlert />
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {erroresClave.length > 0 && (
        <Alert variant="destructive">
          <CircleAlert />
          <AlertDescription>
            <ul className="list-disc pl-4">
              {erroresClave.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}
    </>
  )

  const volver = (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      onClick={() => onVolver(email.trim())}
      disabled={enviando}
    >
      <ArrowLeft data-icon="inline-start" />
      Volver al inicio de sesión
    </Button>
  )

  if (paso === 'pedir') {
    return (
      <>
        <CardHeader>
          <CardTitle className="text-xl font-bold">Recuperar contraseña</CardTitle>
          <CardDescription>
            Escribe tu correo y te enviaremos un código para crear una contraseña nueva.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={onSubmitCorreo} className="flex flex-col gap-5" noValidate>
            {alertas}
            <div className="grid gap-2">
              <Label htmlFor="recuperar-email">Correo</Label>
              <div className="relative">
                <Mail className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  id="recuperar-email"
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                  autoFocus
                  placeholder="tu@correo.com"
                  autoComplete="email"
                  className="pl-9"
                />
              </div>
            </div>
            <Button type="submit" disabled={enviando} className="mt-1 w-full">
              {enviando && <Loader2 className="animate-spin" data-icon="inline-start" />}
              {enviando ? 'Enviando…' : 'Enviar código'}
            </Button>
            <div className="flex justify-start">{volver}</div>
          </form>
        </CardContent>
      </>
    )
  }

  return (
    <>
      <CardHeader>
        <CardTitle className="text-xl font-bold">Crea tu contraseña nueva</CardTitle>
        <CardDescription>
          Escribe el código que te llegó a{' '}
          <span className="font-medium text-foreground">{email.trim()}</span> y tu
          contraseña nueva.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={onSubmitClave} className="flex flex-col gap-5" noValidate>
          {alertas}

          <div className="grid gap-2">
            <Label htmlFor="recuperar-codigo">Código</Label>
            <div className="relative">
              <KeyRound className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                id="recuperar-codigo"
                value={codigo}
                onChange={(e) => setCodigo(e.target.value.replace(/\D/g, '').slice(0, digitos))}
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9]*"
                maxLength={digitos}
                autoFocus
                placeholder={'•'.repeat(digitos)}
                className="pl-9 text-center font-mono text-lg font-semibold tracking-[0.5em]"
              />
            </div>
            <p className="text-xs text-muted-foreground">
              Revisa también la carpeta de correo no deseado.
            </p>
          </div>

          <div className="grid gap-2">
            <Label htmlFor="recuperar-clave">Contraseña nueva</Label>
            <PasswordInput
              id="recuperar-clave"
              conCandado
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="new-password"
              placeholder="Mínimo 10 caracteres"
            />
          </div>

          <div className="grid gap-2">
            <Label htmlFor="recuperar-confirmacion">Confirma la contraseña</Label>
            <PasswordInput
              id="recuperar-confirmacion"
              conCandado
              value={confirmacion}
              onChange={(e) => setConfirmacion(e.target.value)}
              autoComplete="new-password"
              placeholder="Repite la contraseña"
            />
          </div>

          <Button
            type="submit"
            disabled={enviando || codigo.length !== digitos || !password || !confirmacion}
            className="mt-1 w-full"
          >
            {enviando && <Loader2 className="animate-spin" data-icon="inline-start" />}
            {enviando ? 'Guardando…' : 'Cambiar contraseña'}
          </Button>

          <div className="flex items-center justify-between gap-2">
            {volver}
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => void pedirCodigo()}
              disabled={enviando || reenvioEn > 0}
            >
              {reenvioEn > 0 ? `Reenviar en ${reenvioEn} s` : 'Reenviar código'}
            </Button>
          </div>
        </form>
      </CardContent>
    </>
  )
}
