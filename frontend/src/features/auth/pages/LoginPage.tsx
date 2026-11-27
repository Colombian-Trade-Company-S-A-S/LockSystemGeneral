import { useEffect, useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  CircleAlert,
  KeyRound,
  Loader2,
  Lock,
  Mail,
  MailCheck,
  ShieldCheck,
  Timer,
} from 'lucide-react'
import { RecuperarClave } from '@/features/auth/components/RecuperarClave'
import { useAuth } from '@/features/auth/context/auth-context'
import type { DesafioOtp, OtpErrorData } from '@/features/auth/types'
import { config } from '@/lib/config'
import { ApiError } from '@/lib/http/errors'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PasswordInput } from '@/components/ui/password-input'

interface LocationState {
  from?: { pathname: string }
}

// Tema FIJO para el login: redefinimos localmente las variables que el sistema
// de acento (y el modo oscuro) sobrescriben en <html>, para que esta pantalla
// se vea siempre igual — monocromática blanco/negro — sin importar la
// configuración del usuario. Al vivir en el contenedor del login, estas
// variables ganan sobre las de <html> para todo su subárbol.
const STATIC_THEME: React.CSSProperties = {
  colorScheme: 'light',
  '--background': 'oklch(1 0 0)',
  '--foreground': 'oklch(0.145 0 0)',
  '--card': 'oklch(1 0 0)',
  '--card-foreground': 'oklch(0.145 0 0)',
  '--secondary': 'oklch(0.97 0 0)',
  '--secondary-foreground': 'oklch(0.205 0 0)',
  '--muted': 'oklch(0.97 0 0)',
  '--muted-foreground': 'oklch(0.556 0 0)',
  '--destructive': 'oklch(0.577 0.245 27.325)',
  '--border': 'oklch(0.922 0 0)',
  '--input': 'oklch(0.922 0 0)',
  // Acento monocromático: negro tinta, texto blanco.
  '--primary': 'oklch(0.145 0 0)',
  '--primary-foreground': 'oklch(1 0 0)',
  '--ring': 'oklch(0.145 0 0)',
} as React.CSSProperties

// Patrón de rejilla sutil para el panel negro (líneas blancas muy tenues),
// difuminado hacia los bordes con una máscara radial.
const GRID_PATTERN: React.CSSProperties = {
  backgroundImage:
    'linear-gradient(to right, rgba(255,255,255,0.05) 1px, transparent 1px), linear-gradient(to bottom, rgba(255,255,255,0.05) 1px, transparent 1px)',
  backgroundSize: '46px 46px',
  maskImage: 'radial-gradient(ellipse 80% 70% at 50% 40%, #000 40%, transparent 100%)',
  WebkitMaskImage:
    'radial-gradient(ellipse 80% 70% at 50% 40%, #000 40%, transparent 100%)',
}

function BrandLogo({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M3 7a4 4 0 0 1 4-4h6a4 4 0 0 1 4 4c2.5.4 4 2.3 4 5 0 3-2.2 5-6 5-1.6 0-2.9-.4-3.9-1.2-.7.8-1.8 1.2-3.1 1.2H7a4 4 0 0 1-4-4V7Zm5 3a1.2 1.2 0 1 0 0 2.4A1.2 1.2 0 0 0 8 10Z" />
    </svg>
  )
}

const FEATURES = [
  'Inhabilitación remota de televisores',
  'Reportes y auditoría en tiempo real',
  'Control de pines y sincronizaciones',
]

/** Cuerpo de error de los pasos del código, si la respuesta lo trae. */
function datosOtp(err: unknown): OtpErrorData | null {
  if (!(err instanceof ApiError)) return null
  const data = err.data as Partial<OtpErrorData> | undefined
  return data && typeof data.codigo === 'string' ? (data as OtpErrorData) : null
}

export function LoginPage() {
  const { status, login, verificarOtp, reenviarOtp } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [aviso, setAviso] = useState<string | null>(null)

  // Segundo factor: con la contraseña correcta, el backend puede pedir el
  // código que mandó al correo. Mientras haya desafío, se muestra ese paso.
  const [desafio, setDesafio] = useState<DesafioOtp | null>(null)
  const [codigo, setCodigo] = useState('')
  const [reenvioEn, setReenvioEn] = useState(0)
  const [reenviando, setReenviando] = useState(false)

  // "¿Olvidaste tu contraseña?": la tarjeta pasa a RecuperarClave. Al volver,
  // si la clave se cambió, se avisa aquí (`exito`).
  const [recuperando, setRecuperando] = useState(false)
  const [exito, setExito] = useState<string | null>(null)

  function terminarRecuperacion(correo: string, mensaje?: string) {
    setRecuperando(false)
    setEmail(correo)
    setPassword('')
    setError(null)
    setAviso(null)
    setExito(mensaje ?? null)
  }

  // Cuenta atrás para poder pedir otro código (la espera la impone el backend;
  // esto solo evita que el botón invite a algo que va a rechazar).
  useEffect(() => {
    if (reenvioEn <= 0) return
    const t = window.setTimeout(() => setReenvioEn((s) => s - 1), 1000)
    return () => window.clearTimeout(t)
  }, [reenvioEn])

  // Si llegamos aquí porque se cerró la sesión sola, explicamos por qué en vez
  // de dejar al usuario preguntándose qué pasó. La marca se consume al leerla.
  useEffect(() => {
    const motivo = sessionStorage.getItem(config.storage.logoutReason)
    if (!motivo) return
    sessionStorage.removeItem(config.storage.logoutReason)
    setAviso(
      motivo === 'idle'
        ? 'Tu sesión se cerró por inactividad. Ingresa de nuevo para continuar.'
        : 'Tu sesión se cerró desde el servidor. Puede que la hayan cerrado o que la cuenta se haya abierto en otro dispositivo.',
    )
  }, [])

  // Si ya hay sesión, no mostramos el login.
  if (status === 'authenticated') return <Navigate to="/" replace />

  const from = (location.state as LocationState | null)?.from?.pathname ?? '/'

  /** Vuelve al paso de la contraseña (el desafío ya no sirve). */
  function volverAlInicio(mensaje: string | null = null) {
    setDesafio(null)
    setCodigo('')
    setPassword('')
    setReenvioEn(0)
    setError(mensaje)
  }

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    setAviso(null)
    setExito(null)
    setSubmitting(true)
    try {
      const pendiente = await login(email, password)
      if (pendiente) {
        setDesafio(pendiente)
        setCodigo('')
        setReenvioEn(pendiente.reenvio_en)
        return
      }
      navigate(from, { replace: true })
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setError('Credenciales inválidas. Revisa tu correo y contraseña.')
      } else if (err instanceof ApiError && [409, 429, 503].includes(err.status)) {
        // 409: sesión única (cuenta abierta en otro dispositivo, o navegador
        // ocupado por otra cuenta). 429: demasiados intentos. 503: el código
        // no se pudo enviar al correo. El backend explica cada caso.
        setError(err.message)
      } else {
        setError('No fue posible iniciar sesión. Intenta de nuevo.')
      }
    } finally {
      setSubmitting(false)
    }
  }

  async function verificar(valor: string) {
    if (!desafio || submitting) return
    setError(null)
    setAviso(null)
    setSubmitting(true)
    try {
      await verificarOtp(desafio.desafio, valor)
      navigate(from, { replace: true })
    } catch (err) {
      const otp = datosOtp(err)
      if (otp?.reiniciar) {
        volverAlInicio(otp.detail)
      } else if (otp) {
        setError(otp.detail)
        setCodigo('')
      } else if (err instanceof ApiError && [401, 409].includes(err.status)) {
        // Entre la contraseña y el código cambió algo (empresa desactivada,
        // sesión abierta en otro lado): hay que empezar de nuevo.
        volverAlInicio(err.message)
      } else if (err instanceof ApiError && err.status === 429) {
        setError(err.message)
      } else {
        setError('No fue posible validar el código. Intenta de nuevo.')
      }
    } finally {
      setSubmitting(false)
    }
  }

  function onSubmitCodigo(e: React.FormEvent) {
    e.preventDefault()
    void verificar(codigo)
  }

  function onCambioCodigo(valor: string) {
    const limpio = valor.replace(/\D/g, '').slice(0, desafio?.digitos ?? 6)
    setCodigo(limpio)
    // Completo (tecleado o pegado desde el correo): se valida solo.
    if (desafio && limpio.length === desafio.digitos) void verificar(limpio)
  }

  async function reenviar() {
    if (!desafio || reenviando) return
    setError(null)
    setReenviando(true)
    try {
      const nuevo = await reenviarOtp(desafio.desafio)
      setDesafio(nuevo)
      setCodigo('')
      setReenvioEn(nuevo.reenvio_en)
      setAviso(`Te enviamos un código nuevo a ${nuevo.destino}.`)
    } catch (err) {
      const otp = datosOtp(err)
      if (otp?.reiniciar) {
        volverAlInicio(otp.detail)
      } else if (otp?.espera_segundos) {
        setReenvioEn(otp.espera_segundos)
        setError(otp.detail)
      } else if (err instanceof ApiError) {
        setError(err.message)
      } else {
        setError('No fue posible reenviar el código. Intenta de nuevo.')
      }
    } finally {
      setReenviando(false)
    }
  }

  return (
    <div style={STATIC_THEME} className="flex min-h-screen bg-background text-foreground">
      {/* Panel izquierdo (marca) — negro, oculto en móvil */}
      <div className="relative hidden w-1/2 flex-col justify-between overflow-hidden bg-[#0a0a0a] p-14 text-white lg:flex">
        {/* Rejilla sutil */}
        <div className="pointer-events-none absolute inset-0" style={GRID_PATTERN} />
        {/* Halos difusos en blanco/gris para dar profundidad */}
        <div className="pointer-events-none absolute -top-32 -right-24 size-[26rem] rounded-full bg-white/[0.07] blur-3xl" />
        <div className="pointer-events-none absolute -bottom-40 -left-24 size-[26rem] rounded-full bg-white/[0.04] blur-3xl" />

        {/* Logo */}
        <div className="relative flex items-center gap-3">
          <div className="flex size-11 items-center justify-center rounded-xl bg-white/10 ring-1 ring-white/15 backdrop-blur">
            <BrandLogo className="size-6" />
          </div>
          <span className="text-xl font-extrabold tracking-tight">Locking System</span>
        </div>

        {/* Titular + features */}
        <div className="relative">
          <div className="mb-6 inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/[0.06] px-3 py-1 text-xs font-medium text-white/70 backdrop-blur">
            <ShieldCheck className="size-3.5" />
            Plataforma de control
          </div>

          <h1 className="text-5xl font-extrabold leading-[1.05] tracking-tight">
            Control total de
            <br />
            tus televisores
          </h1>
          <p className="mt-5 max-w-sm text-lg text-white/60">
            Gestiona la inhabilitación de tus televisores Locking System desde un
            solo lugar.
          </p>

          <ul className="mt-9 flex flex-col gap-3.5">
            {FEATURES.map((f) => (
              <li key={f} className="flex items-center gap-3 text-white/80">
                <CheckCircle2 className="size-5 shrink-0 text-white" />
                <span className="text-sm">{f}</span>
              </li>
            ))}
          </ul>
        </div>

        <p className="relative text-xs text-white/40">
          © {new Date().getFullYear()} Locking System · Colombian Trade Company
        </p>
      </div>

      {/* Panel derecho (formulario) */}
      <div className="flex w-full items-center justify-center bg-muted/40 px-6 py-10 lg:w-1/2">
        <div className="w-full max-w-sm">
          {/* Marca compacta para móvil (el panel negro está oculto) */}
          <div className="mb-8 flex items-center justify-center gap-2.5 lg:hidden">
            <div className="flex size-10 items-center justify-center rounded-xl bg-[#0a0a0a] text-white shadow-sm">
              <BrandLogo className="size-5" />
            </div>
            <span className="text-lg font-extrabold tracking-tight text-foreground">
              Locking System
            </span>
          </div>

          <Card className="border-border/70 shadow-xl shadow-black/5">
            {recuperando ? (
              <RecuperarClave emailInicial={email} onVolver={terminarRecuperacion} />
            ) : (
            <>
            <CardHeader>
              <CardTitle className="text-xl font-bold">
                {desafio ? 'Verifica tu identidad' : 'Iniciar sesión'}
              </CardTitle>
              <CardDescription>
                {desafio ? (
                  <>
                    Enviamos un código de {desafio.digitos} dígitos a{' '}
                    <span className="font-medium text-foreground">{desafio.destino}</span>.
                    Vence en {Math.max(1, Math.ceil(desafio.expira_en / 60))} minutos.
                  </>
                ) : (
                  'Ingresa con tu correo y contraseña para continuar.'
                )}
              </CardDescription>
            </CardHeader>
            <CardContent>
              {desafio ? (
                <form onSubmit={onSubmitCodigo} className="flex flex-col gap-5" noValidate>
                  {aviso && !error && (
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

                  <div className="grid gap-2">
                    <Label htmlFor="codigo">Código de verificación</Label>
                    <div className="relative">
                      <KeyRound className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
                      <Input
                        id="codigo"
                        value={codigo}
                        onChange={(e) => onCambioCodigo(e.target.value)}
                        inputMode="numeric"
                        autoComplete="one-time-code"
                        pattern="[0-9]*"
                        maxLength={desafio.digitos}
                        autoFocus
                        disabled={submitting}
                        placeholder={'•'.repeat(desafio.digitos)}
                        aria-describedby="codigo-ayuda"
                        className="pl-9 text-center font-mono text-lg font-semibold tracking-[0.5em]"
                      />
                    </div>
                    <p id="codigo-ayuda" className="text-xs text-muted-foreground">
                      Revisa también la carpeta de correo no deseado.
                    </p>
                  </div>

                  <Button
                    type="submit"
                    disabled={submitting || codigo.length !== desafio.digitos}
                    className="mt-1 w-full"
                  >
                    {submitting && <Loader2 className="animate-spin" data-icon="inline-start" />}
                    {submitting ? 'Verificando…' : 'Verificar'}
                  </Button>

                  <div className="flex items-center justify-between gap-2 text-sm">
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => volverAlInicio()}
                      disabled={submitting}
                    >
                      <ArrowLeft data-icon="inline-start" />
                      Volver
                    </Button>
                    {desafio.reenvios_restantes > 0 && (
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={reenviar}
                        disabled={reenviando || submitting || reenvioEn > 0}
                      >
                        {reenviando && (
                          <Loader2 className="animate-spin" data-icon="inline-start" />
                        )}
                        {reenvioEn > 0 ? `Reenviar en ${reenvioEn} s` : 'Reenviar código'}
                      </Button>
                    )}
                  </div>
                </form>
              ) : (
              <form onSubmit={onSubmit} className="flex flex-col gap-5" noValidate>
                {exito && !error && (
                  <Alert>
                    <CheckCircle2 />
                    <AlertDescription>{exito}</AlertDescription>
                  </Alert>
                )}

                {aviso && !error && (
                  <Alert>
                    <Timer />
                    <AlertDescription>{aviso}</AlertDescription>
                  </Alert>
                )}

                {error && (
                  <Alert variant="destructive">
                    <CircleAlert />
                    <AlertDescription>{error}</AlertDescription>
                  </Alert>
                )}

                <div className="grid gap-2">
                  <Label htmlFor="email">Correo</Label>
                  <div className="relative">
                    <Mail className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
                    <Input
                      id="email"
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

                <div className="grid gap-2">
                  <div className="flex items-center justify-between gap-2">
                    <Label htmlFor="password">Contraseña</Label>
                    <button
                      type="button"
                      onClick={() => {
                        setError(null)
                        setAviso(null)
                        setExito(null)
                        setRecuperando(true)
                      }}
                      className="text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline focus-visible:underline focus-visible:outline-none"
                    >
                      ¿Olvidaste tu contraseña?
                    </button>
                  </div>
                  <PasswordInput
                    id="password"
                    conCandado
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                    placeholder="••••••••"
                    autoComplete="current-password"
                  />
                </div>

                <Button type="submit" disabled={submitting} className="mt-1 w-full group">
                  {submitting && <Loader2 className="animate-spin" data-icon="inline-start" />}
                  {submitting ? 'Ingresando…' : 'Iniciar sesión'}
                  {!submitting && (
                    <ArrowRight
                      className="transition-transform group-hover:translate-x-0.5"
                      data-icon="inline-end"
                    />
                  )}
                </Button>
              </form>
              )}
            </CardContent>
            </>
            )}
          </Card>

          <p className="mt-6 flex items-center justify-center gap-1.5 text-center text-xs text-muted-foreground">
            <Lock className="size-3" />
            Conexión segura · Acceso restringido
          </p>
        </div>
      </div>
    </div>
  )
}
