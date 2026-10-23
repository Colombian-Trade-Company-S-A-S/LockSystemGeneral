// Gestión de las API-keys de integración de UNA empresa. Solo el administrador
// general llega aquí (la página de Empresas ya es superadmin-only).
//
// La clave en claro se muestra UNA sola vez, justo al crearla: el backend solo
// guarda su hash. Por eso, tras crearla, se resalta con un aviso de "cópiala
// ahora". Revocar no borra: desactiva la clave (deja de autenticar).

import { useEffect, useState } from 'react'
import {
  Check,
  Copy,
  KeyRound,
  Loader2,
  Plus,
  ShieldCheck,
  TriangleAlert,
} from 'lucide-react'
import {
  empresasApi,
  type ApiKey,
  type ApiKeyCreada,
  type Empresa,
} from '@/features/empresas/api/empresas.api'
import { ApiError } from '@/lib/http/errors'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'

function mensajeDeError(err: unknown): string {
  if (err instanceof ApiError && err.data && typeof err.data === 'object') {
    const data = err.data as Record<string, unknown>
    const primero = Object.values(data)[0]
    if (primero) return Array.isArray(primero) ? String(primero[0]) : String(primero)
  }
  // `||` y no `??`: un 500 sin cuerpo trae el statusText vacío (HTTP/2 no lo
  // manda), y un mensaje vacío dejaba el diálogo sin ninguna respuesta.
  return (err as Error)?.message || 'Error inesperado. Intenta de nuevo.'
}

// Límites espejo de empresas/api/serializers.py (el backend es el guardia).
const NOMBRE_MAX = 100
const IPS_MAX_ENTRADAS = 20
const IPS_MAX_CARACTERES = 1000
const CAMPOS = ['nombre', 'ips_permitidas', 'expira'] as const

const OCTETO = '(25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)'
const IPV4_RE = new RegExp(`^${OCTETO}(\\.${OCTETO}){3}$`)

function esIpv6(valor: string): boolean {
  if (!valor.includes(':') || !/^[0-9a-fA-F:.]+$/.test(valor)) return false
  try {
    // El parser de URL del navegador valida IPv6 completo (abreviaturas, ::).
    return Boolean(new URL(`http://[${valor}]/`))
  } catch {
    return false
  }
}

/** IP o rango CIDR, IPv4 o IPv6 (p. ej. 190.0.0.1 o 192.168.1.0/24). */
function esIpOCidr(entrada: string): boolean {
  const partes = entrada.split('/')
  if (partes.length > 2) return false
  const [ip, mascara] = partes
  const maxMascara = IPV4_RE.test(ip) ? 32 : esIpv6(ip) ? 128 : -1
  if (maxMascara < 0) return false
  if (mascara === undefined) return true
  return /^\d{1,3}$/.test(mascara) && Number(mascara) <= maxMascara
}

/** Mensaje de error de la lista de IPs, o null si es válida. */
function validarIps(texto: string): string | null {
  const entradas = texto
    .split(/[\n,]/)
    .map((e) => e.trim())
    .filter(Boolean)
  if (entradas.length > IPS_MAX_ENTRADAS) return `Máximo ${IPS_MAX_ENTRADAS} IPs o rangos.`
  const invalida = entradas.find((e) => !esIpOCidr(e))
  if (!invalida) return null
  const muestra = invalida.length > 40 ? `${invalida.slice(0, 40)}…` : invalida
  return `«${muestra}» no es una IP ni un rango CIDR válido (p. ej. 190.0.0.1 o 192.168.1.0/24).`
}

function FieldError({ msg }: { msg?: string }) {
  if (!msg) return null
  return <p className="text-xs text-destructive [overflow-wrap:anywhere]">{msg}</p>
}

interface Props {
  empresa: Empresa | null
  onClose: () => void
}

export function ApiKeysDialog({ empresa, onClose }: Props) {
  const [keys, setKeys] = useState<ApiKey[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const [nombre, setNombre] = useState('')
  const [ips, setIps] = useState('')
  const [expira, setExpira] = useState('')
  const [endurecer, setEndurecer] = useState(false)
  const [campos, setCampos] = useState<Record<string, string>>({})
  const [creando, setCreando] = useState(false)
  // Clave recién creada: se muestra en claro una única vez.
  const [creada, setCreada] = useState<ApiKeyCreada | null>(null)
  const [copiada, setCopiada] = useState(false)

  useEffect(() => {
    if (!empresa) return
    setLoading(true)
    setError(null)
    setCreada(null)
    setNombre('')
    setIps('')
    setExpira('')
    setEndurecer(false)
    setCampos({})
    empresasApi
      .listApiKeys(empresa.id)
      .then(setKeys)
      .catch((e) => setError(mensajeDeError(e)))
      .finally(() => setLoading(false))
  }, [empresa])

  async function crear(e: React.FormEvent) {
    e.preventDefault()
    if (!empresa) return
    setError(null)

    // El backend valida lo mismo; esto solo evita el viaje y pone el error
    // debajo del campo que toca.
    const errores: Record<string, string> = {}
    if (!nombre.trim()) errores.nombre = 'Ponle un nombre para identificar al integrador.'
    else if (nombre.trim().length > NOMBRE_MAX)
      errores.nombre = `El nombre no puede superar ${NOMBRE_MAX} caracteres.`
    const errorIps = endurecer ? validarIps(ips) : null
    if (errorIps) errores.ips_permitidas = errorIps
    setCampos(errores)
    if (Object.keys(errores).length) return

    setCreando(true)
    try {
      const nueva = await empresasApi.crearApiKey(empresa.id, {
        nombre: nombre.trim(),
        // Solo se mandan si el usuario decidió endurecer; si no, la clave queda
        // abierta (uso por defecto). La fecha va como día (AAAA-MM-DD): la
        // clave caduca a las 00:00 de ese día, hora del servidor.
        ...(endurecer && ips.trim() ? { ips_permitidas: ips.trim() } : {}),
        ...(endurecer && expira ? { expira } : {}),
      })
      setCreada(nueva)
      setNombre('')
      setIps('')
      setExpira('')
      setEndurecer(false)
      const lista = await empresasApi.listApiKeys(empresa.id)
      setKeys(lista)
    } catch (err) {
      // Lo que el backend rechaza por campo va debajo de ese campo; cualquier
      // otra cosa (500, red caída) va arriba, pero SIEMPRE con un mensaje.
      const data =
        err instanceof ApiError && err.data && typeof err.data === 'object'
          ? (err.data as Record<string, unknown>)
          : null
      const porCampo: Record<string, string> = {}
      for (const campo of CAMPOS) {
        const v = data?.[campo]
        if (v) porCampo[campo] = Array.isArray(v) ? String(v[0]) : String(v)
      }
      setCampos(porCampo)
      // Un error de IPs o fecha con el bloque plegado no se vería: se abre.
      if (porCampo.ips_permitidas || porCampo.expira) setEndurecer(true)
      if (!Object.keys(porCampo).length) setError(mensajeDeError(err))
    } finally {
      setCreando(false)
    }
  }

  async function revocar(key: ApiKey) {
    if (!empresa) return
    try {
      await empresasApi.revocarApiKey(empresa.id, key.id)
      setKeys((prev) =>
        prev.map((k) => (k.id === key.id ? { ...k, activa: false } : k)),
      )
    } catch (err) {
      setError(mensajeDeError(err))
    }
  }

  function copiar(texto: string) {
    navigator.clipboard.writeText(texto).then(() => {
      setCopiada(true)
      setTimeout(() => setCopiada(false), 2000)
    })
  }

  return (
    <Dialog open={!!empresa} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <KeyRound className="size-4" /> Claves de integración
          </DialogTitle>
          <DialogDescription>
            {empresa?.nombre}. Un integrador usa estas claves para consultar y
            operar los televisores de esta empresa por su serial.
          </DialogDescription>
        </DialogHeader>

        {error && (
          <Alert variant="destructive">
            <TriangleAlert />
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}

        {creada && (
          <Alert className="border-amber-500/40 text-amber-700 dark:text-amber-400">
            <TriangleAlert />
            <AlertTitle>Copia la clave ahora — no se vuelve a mostrar</AlertTitle>
            {/* El nombre y la clave se parten donde haga falta: un nombre largo
                sin espacios desbordaba la ventana (hallazgo QA EXUS). */}
            <AlertDescription className="min-w-0 text-amber-700 dark:text-amber-400">
              <p className="mt-1 text-xs [overflow-wrap:anywhere]">
                Clave de «{creada.nombre}»
              </p>
              <div className="mt-2 flex min-w-0 flex-wrap items-center gap-2">
                <code className="min-w-0 flex-1 break-all rounded-md bg-background/60 px-2 py-1 font-mono text-xs select-all">
                  {creada.clave}
                </code>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => copiar(creada.clave)}
                >
                  {copiada ? <Check /> : <Copy />}
                  {copiada ? 'Copiada' : 'Copiar'}
                </Button>
              </div>
            </AlertDescription>
          </Alert>
        )}

        <form onSubmit={crear} noValidate className="space-y-3">
          <div className="flex items-start gap-2">
            <div className="grid min-w-0 flex-1 gap-2">
              <Label htmlFor="key_nombre">Nombre del integrador</Label>
              <Input
                id="key_nombre"
                value={nombre}
                onChange={(e) => setNombre(e.target.value)}
                maxLength={NOMBRE_MAX}
                placeholder="Ej. ERP de Google"
                aria-invalid={!!campos.nombre}
                required
              />
              {campos.nombre ? (
                <FieldError msg={campos.nombre} />
              ) : (
                <p className="text-right text-xs text-muted-foreground tabular-nums">
                  {nombre.length}/{NOMBRE_MAX}
                </p>
              )}
            </div>
            {/* mt-7: alinea el botón con el campo, no con el contador. */}
            <Button type="submit" className="mt-7" disabled={creando || !nombre.trim()}>
              {creando ? <Loader2 className="animate-spin" /> : <Plus />}
              Generar clave
            </Button>
          </div>

          <button
            type="button"
            onClick={() => setEndurecer((v) => !v)}
            className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground"
          >
            <ShieldCheck className="size-3.5" />
            {endurecer ? 'Ocultar' : 'Endurecer (opcional): limitar IPs y caducidad'}
          </button>

          {endurecer && (
            <div className="grid gap-3 rounded-lg border border-dashed p-3">
              <div className="grid gap-1.5">
                <Label htmlFor="key_ips" className="text-xs">
                  IPs o rangos permitidos (uno por línea)
                </Label>
                <textarea
                  id="key_ips"
                  value={ips}
                  onChange={(e) => setIps(e.target.value)}
                  placeholder={'190.0.0.5\n10.0.0.0/24'}
                  rows={3}
                  maxLength={IPS_MAX_CARACTERES}
                  aria-invalid={!!campos.ips_permitidas}
                  className="max-h-40 w-full resize-y rounded-md border bg-transparent px-3 py-2 font-mono text-xs break-all aria-invalid:border-destructive"
                />
                {campos.ips_permitidas ? (
                  <FieldError msg={campos.ips_permitidas} />
                ) : (
                  <p className="text-xs text-muted-foreground">
                    IPs (190.0.0.5) o rangos CIDR (10.0.0.0/24), uno por línea,
                    máximo {IPS_MAX_ENTRADAS}. Vacío = la clave funciona desde
                    cualquier IP.
                  </p>
                )}
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="key_expira" className="text-xs">
                  Caduca el (opcional)
                </Label>
                <Input
                  id="key_expira"
                  type="date"
                  value={expira}
                  onChange={(e) => setExpira(e.target.value)}
                  aria-invalid={!!campos.expira}
                  className="w-fit"
                />
                <FieldError msg={campos.expira} />
              </div>
            </div>
          )}
        </form>

        <div className="max-h-72 overflow-y-auto">
          {loading ? (
            <div className="space-y-2">
              <Skeleton className="h-9 w-full" />
              <Skeleton className="h-9 w-full" />
            </div>
          ) : keys.length === 0 ? (
            <p className="py-6 text-center text-sm text-muted-foreground">
              Esta empresa aún no tiene claves de integración.
            </p>
          ) : (
            <ul className="divide-y">
              {keys.map((k) => (
                <li key={k.id} className="flex items-center gap-3 py-2.5">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium" title={k.nombre}>
                      {k.nombre}
                    </p>
                    <p className="truncate text-xs text-muted-foreground">
                      <code>{k.prefijo}…</code> · creada{' '}
                      {new Date(k.creada).toLocaleDateString()}
                      {k.ultimo_uso
                        ? ` · último uso ${new Date(k.ultimo_uso).toLocaleDateString()}`
                        : ' · sin uso'}
                    </p>
                    {(k.ips_permitidas.trim() || k.expira) && (
                      <p className="mt-0.5 flex flex-wrap items-center gap-1 text-xs text-muted-foreground [overflow-wrap:anywhere]">
                        <ShieldCheck className="size-3" />
                        {k.ips_permitidas.trim() && (
                          <span>
                            IPs:{' '}
                            {k.ips_permitidas
                              .split(/[\n,]/)
                              .map((s) => s.trim())
                              .filter(Boolean)
                              .join(', ')}
                          </span>
                        )}
                        {k.expira && (
                          <span>· caduca {new Date(k.expira).toLocaleDateString()}</span>
                        )}
                      </p>
                    )}
                  </div>
                  {k.activa ? (
                    <>
                      <Badge variant="secondary">Activa</Badge>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => revocar(k)}
                      >
                        Revocar
                      </Button>
                    </>
                  ) : (
                    <Badge variant="outline" className="text-muted-foreground">
                      Revocada
                    </Badge>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
