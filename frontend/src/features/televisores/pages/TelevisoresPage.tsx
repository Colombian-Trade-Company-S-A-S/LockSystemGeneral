import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  CircleX,
  Download,
  Eye,
  ListChecks,
  Loader2,
  Lock,
  LockOpen,
  Plus,
  ShieldCheck,
  SquarePen,
  Upload,
} from 'lucide-react'
import { recordarRef, televisoresApi } from '@/features/televisores/api/televisores.api'
import { useTelevisores } from '@/features/televisores/api/televisores.queries'
import { usePermissions } from '@/features/auth/usePermissions'
import type { BulkSyncStatus } from '@/features/televisores/types'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'

const PAGE_SIZE = 10

function EstadoBadge({ inhabilitado }: { inhabilitado: boolean }) {
  return inhabilitado ? (
    <Badge variant="secondary">
      <Lock />
      Inhabilitado
    </Badge>
  ) : (
    <Badge variant="outline" className="text-muted-foreground">
      <LockOpen />
      Habilitado
    </Badge>
  )
}

export function TelevisoresPage() {
  const { canOperate, isConsulta } = usePermissions()
  const [page, setPage] = useState(1)
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [valJob, setValJob] = useState<BulkSyncStatus | null>(null)
  const [validando, setValidando] = useState(false)
  const [cancelandoVal, setCancelandoVal] = useState(false)
  const [exportandoVal, setExportandoVal] = useState(false)
  const valPollRef = useRef<number | null>(null)

  // Lista cacheada: navegar entre páginas ya vistas es instantáneo y se
  // revalida en segundo plano. La página anterior se conserva mientras carga la
  // siguiente (keepPreviousData), así la tabla no parpadea a vacío.
  const {
    data,
    isPending,
    isFetching,
    isError,
    error: listError,
    isPlaceholderData,
  } = useTelevisores(search, page)
  const items = data?.results ?? []
  const count = data?.count ?? 0
  // Consulta no ve el N° de crédito (el backend ni lo manda).
  const columnas = isConsulta ? 4 : 5

  // Consulta solo abre el detalle de un televisor que encontró por serial o MAC
  // completos: se recuerda ese dato para mandarlo como `ref` (ver televisores.api).
  useEffect(() => {
    // Mientras llega la nueva búsqueda se muestran las filas de la anterior
    // (keepPreviousData): no se les asocia el texto nuevo.
    if (!isConsulta || !search || isPlaceholderData) return
    for (const tv of data?.results ?? []) recordarRef(tv.id, search)
  }, [isConsulta, search, data, isPlaceholderData])

  const detalle = (id: number) =>
    isConsulta && search
      ? `/televisores/${id}?ref=${encodeURIComponent(search)}`
      : `/televisores/${id}`

  useEffect(() => {
    return () => {
      if (valPollRef.current) window.clearInterval(valPollRef.current)
    }
  }, [])

  function onSearch(e: React.FormEvent) {
    e.preventDefault()
    setPage(1)
    setSearch(query.trim())
  }

  async function validacionMasiva() {
    setError(null)
    setValidando(true)
    setValJob(null)
    try {
      const { job } = await televisoresApi.validarMasivo()
      if (valPollRef.current) window.clearInterval(valPollRef.current)
      valPollRef.current = window.setInterval(async () => {
        try {
          const s = await televisoresApi.validarMasivoStatus(job)
          setValJob(s)
          if (s.finalizado && valPollRef.current) {
            window.clearInterval(valPollRef.current)
            setValidando(false)
          }
        } catch {
          // transitorio
        }
      }, 2000) // cada 2 s: tiene su propio límite en el backend (common/limites.py)
    } catch (e) {
      setError((e as Error).message)
      setValidando(false)
    }
  }

  async function cancelarValidacion() {
    if (!valJob) return
    setCancelandoVal(true)
    try {
      const s = await televisoresApi.cancelarValidarMasivo(valJob.id)
      setValJob(s)
      if (s.finalizado && valPollRef.current) {
        window.clearInterval(valPollRef.current)
        valPollRef.current = null
        setValidando(false)
      }
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setCancelandoVal(false)
    }
  }

  async function exportarValidacion() {
    if (!valJob) return
    setExportandoVal(true)
    try {
      await televisoresApi.exportarValidarMasivo(valJob.id)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setExportandoVal(false)
    }
  }

  const totalPages = Math.max(1, Math.ceil(count / PAGE_SIZE))

  // Esqueletos solo en la PRIMERA carga (sin datos aún). Al paginar/buscar,
  // `isFetching` atenúa las filas anteriores hasta que llega la nueva página.
  const showSkeleton = isPending
  const refreshing = isFetching && !isPending
  // Un error de acción (validación) o, en su defecto, el de la lista.
  const displayError = error ?? (isError ? (listError as Error).message : null)

  return (
    <div className="mx-auto max-w-6xl">
      <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground">Televisores</h1>
          <p className="mt-0.5 text-sm text-muted-foreground">
            Parque de dispositivos, estados y reportes.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canOperate && (
            <>
              <Button variant="outline" onClick={validacionMasiva} disabled={validando}>
                {validando ? <Loader2 className="animate-spin" /> : <ShieldCheck />}
                {validando ? 'Validando…' : 'Validación masiva'}
              </Button>
              <Button variant="outline" render={<Link to="/televisores/importar" />}>
                <Upload />
                Enrolar Televisores
              </Button>
              <Button variant="outline" render={<Link to="/televisores/enrolar-estado" />}>
                <ListChecks />
                Enrolar Estado
              </Button>
            </>
          )}
          {canOperate && (
            <Button render={<Link to="/televisores/nuevo" />}>
              <Plus />
              Nuevo
            </Button>
          )}
        </div>
      </div>

      <form onSubmit={onSearch} className="mb-4 flex max-w-sm gap-2">
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={isConsulta ? 'Serial o MAC completos' : 'Buscar MAC, serial, crédito…'}
        />
        <Button type="submit" variant="outline">
          Buscar
        </Button>
      </form>

      {displayError && (
        <Alert variant="destructive" className="mb-4">
          <CircleAlert />
          <AlertTitle>Ocurrió un problema</AlertTitle>
          <AlertDescription>{displayError}</AlertDescription>
        </Alert>
      )}

      <Card className="gap-0 overflow-hidden p-0">
        <Table
          aria-busy={refreshing}
          className={
            refreshing ? 'opacity-60 transition-opacity duration-200' : undefined
          }
        >
          <TableHeader>
            <TableRow>
              <TableHead>Número de serial</TableHead>
              <TableHead>Dirección MAC</TableHead>
              {!isConsulta && <TableHead>N° Crédito</TableHead>}
              <TableHead>Estado</TableHead>
              <TableHead className="text-right">Acciones</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {showSkeleton ? (
              Array.from({ length: 6 }).map((_, i) => (
                <TableRow key={i}>
                  {Array.from({ length: columnas }).map((__, j) => (
                    <TableCell key={j}>
                      <Skeleton className="h-4 w-full max-w-36" />
                    </TableCell>
                  ))}
                </TableRow>
              ))
            ) : items.length === 0 ? (
              <TableRow>
                <TableCell colSpan={columnas} className="h-24 text-center text-muted-foreground">
                  {isConsulta ? (
                    search ? (
                      <>
                        No hay ningún televisor con el serial o la MAC “{search}”. Revisa
                        que esté completo.
                      </>
                    ) : (
                      <>Escribe el serial o la MAC completos del televisor para consultarlo.</>
                    )
                  ) : search ? (
                    <>No se encontraron televisores para “{search}”.</>
                  ) : (
                    <>
                      Aún no hay televisores registrados.{' '}
                      {canOperate && (
                        <Link to="/televisores/nuevo" className="font-medium underline">
                          Crea el primero
                        </Link>
                      )}
                    </>
                  )}
                </TableCell>
              </TableRow>
            ) : (
              items.map((tv) => (
                <TableRow key={tv.id}>
                  <TableCell className="font-medium">
                    <Link to={detalle(tv.id)} className="hover:underline">
                      {tv.serial_number || '—'}
                    </Link>
                  </TableCell>
                  <TableCell>{tv.mac_address}</TableCell>
                  {!isConsulta && (
                    <TableCell className="break-all">{tv.numero_credito || '—'}</TableCell>
                  )}
                  <TableCell>
                    <EstadoBadge inhabilitado={tv.inhabilitado} />
                  </TableCell>
                  <TableCell className="text-right">
                    <div className="flex items-center justify-end gap-1.5">
                      {canOperate ? (
                        <>
                          <Button
                            variant="outline"
                            size="sm"
                            render={<Link to={`/televisores/${tv.id}/estado`} />}
                          >
                            Estado
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            render={<Link to={`/televisores/${tv.id}/editar`} />}
                          >
                            <SquarePen />
                            Editar
                          </Button>
                        </>
                      ) : (
                        <Button
                          variant="outline"
                          size="sm"
                          render={<Link to={detalle(tv.id)} />}
                        >
                          <Eye />
                          Ver
                        </Button>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </Card>

      {totalPages > 1 && (
        <div className="mt-4 flex items-center justify-end gap-2 text-sm text-muted-foreground">
          <span>
            Página {page} de {totalPages}
          </span>
          <Button
            variant="outline"
            size="icon-sm"
            disabled={page <= 1}
            onClick={() => setPage((p) => p - 1)}
            aria-label="Anterior"
          >
            <ChevronLeft />
          </Button>
          <Button
            variant="outline"
            size="icon-sm"
            disabled={page >= totalPages}
            onClick={() => setPage((p) => p + 1)}
            aria-label="Siguiente"
          >
            <ChevronRight />
          </Button>
        </div>
      )}

      {/* Modal de validación masiva */}
      <Dialog
        open={!!valJob}
        onOpenChange={(open) => {
          if (!open && valJob?.finalizado) setValJob(null)
        }}
      >
        <DialogContent showCloseButton={!!valJob?.finalizado} className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>
              {valJob?.estado === 'cancelado'
                ? 'Validación cancelada'
                : valJob?.finalizado
                  ? 'Validación completada'
                  : 'Validando con el portal…'}
            </DialogTitle>
            <DialogDescription>
              {valJob ? `${valJob.procesados}/${valJob.total} procesados` : ''}
            </DialogDescription>
          </DialogHeader>

          {valJob && (
            <div className="space-y-4">
              <div>
                <div className="mb-1 text-3xl font-bold tabular-nums text-foreground">
                  {valJob.porcentaje}%
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
                  <div
                    className="h-full rounded-full bg-primary transition-all duration-300"
                    style={{ width: `${valJob.porcentaje}%` }}
                  />
                </div>
              </div>

              {valJob.finalizado && (
                <div className="flex flex-wrap gap-2">
                  <Badge variant="secondary">Coinciden: {valJob.ok_count}</Badge>
                  {valJob.error_count > 0 && (
                    <Badge variant="outline">A sincronizar: {valJob.error_count}</Badge>
                  )}
                </div>
              )}

              {valJob.items.length > 0 && (
                <div className="max-h-[45vh] overflow-auto rounded-lg border">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>MAC</TableHead>
                        <TableHead>Portal</TableHead>
                        <TableHead>App</TableHead>
                        <TableHead>Coincide</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {valJob.items.map((it) => (
                        <TableRow key={it.id}>
                          <TableCell className="font-medium">{it.mac_address}</TableCell>
                          <TableCell>
                            {it.remoto_inhabilitado === null
                              ? '—'
                              : it.remoto_inhabilitado
                                ? 'Inhabilitado'
                                : 'Habilitado'}
                          </TableCell>
                          <TableCell>
                            {it.local_inhabilitado === null
                              ? '—'
                              : it.local_inhabilitado
                                ? 'Inhabilitado'
                                : 'Habilitado'}
                          </TableCell>
                          <TableCell>
                            {it.coincide === true ? (
                              <Badge variant="secondary">Sí</Badge>
                            ) : it.estado === 'error' && it.coincide === null ? (
                              <Badge variant="outline">Error</Badge>
                            ) : it.coincide === false ? (
                              <Badge variant="outline">No</Badge>
                            ) : (
                              <Badge variant="outline">…</Badge>
                            )}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              )}
            </div>
          )}

          {valJob && !valJob.finalizado && (
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={cancelarValidacion}
                disabled={cancelandoVal}
              >
                {cancelandoVal ? (
                  <Loader2 className="animate-spin" data-icon="inline-start" />
                ) : (
                  <CircleX data-icon="inline-start" />
                )}
                {cancelandoVal ? 'Cancelando…' : 'Cancelar'}
              </Button>
            </DialogFooter>
          )}

          {valJob?.finalizado && (
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={exportarValidacion}
                disabled={exportandoVal}
              >
                {exportandoVal ? (
                  <Loader2 className="animate-spin" data-icon="inline-start" />
                ) : (
                  <Download data-icon="inline-start" />
                )}
                {exportandoVal ? 'Exportando…' : 'Exportar Excel'}
              </Button>
              <Button onClick={() => setValJob(null)}>Cerrar</Button>
            </DialogFooter>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}
