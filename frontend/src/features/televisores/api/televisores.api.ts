import { apiDownload, apiFetch } from '@/lib/http/client'
import { queryRango, type RangoFiltro } from '@/features/televisores/api/registros.api'
import type { Paginated } from '@/shared/types'
import type {
  BulkSyncStatus,
  EnrolarEstadoResult,
  ImportResult,
  PincodeRow,
  PinCodesResponse,
  RegistrosResumen,
  SincronizacionRow,
  SyncJobRecord,
  SyncLaunch,
  SyncStatus,
  Televisor,
  TelevisorInput,
  UsarPincodeResult,
  ValidarResult,
} from '@/features/televisores/types'

const pageQs = (page: number) => (page > 1 ? `?page=${page}` : '')

// --- Rol Consulta: referencia del televisor (informe de Fibex, vulns 2 y 3) ---
// El backend solo le muestra a Consulta un televisor cuyo serial o MAC escribió
// completos, y para todo lo que cuelga del detalle exige ese dato en `?ref=`
// (sin él, 404). Se recuerda por id en sessionStorage al encontrarlo, y `tv()`
// lo agrega a cada URL del televisor. A admin/operador no les cambia nada: el
// backend ignora el parámetro.
const REF_KEY = 'ls.tv-ref'

function leerRefs(): Record<string, string> {
  try {
    return JSON.parse(sessionStorage.getItem(REF_KEY) ?? '{}')
  } catch {
    return {}
  }
}

export function recordarRef(id: number | string, ref: string) {
  const refs = leerRefs()
  if (refs[String(id)] === ref) return
  refs[String(id)] = ref
  sessionStorage.setItem(REF_KEY, JSON.stringify(refs))
}

/** URL de un recurso del televisor `id`, con su `ref` si se conoce. */
function tv(id: number | string, sub = '', query = '') {
  const params = new URLSearchParams(query.replace(/^\?/, ''))
  const ref = leerRefs()[String(id)]
  if (ref) params.set('ref', ref)
  const qs = params.toString()
  return `/api/televisores/${id}/${sub}${qs ? `?${qs}` : ''}`
}

export const televisoresApi = {
  list: (search = '', page = 1) => {
    const params = new URLSearchParams()
    if (search) params.set('search', search)
    if (page > 1) params.set('page', String(page))
    const qs = params.toString()
    return apiFetch<Paginated<Televisor>>(
      `/api/televisores/${qs ? `?${qs}` : ''}`,
    )
  },

  get: (id: number | string) =>
    apiFetch<Televisor>(tv(id)),

  create: (data: TelevisorInput) =>
    apiFetch<Televisor>('/api/televisores/', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  update: (id: number | string, data: Partial<TelevisorInput>) =>
    apiFetch<Televisor>(tv(id), {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  remove: (id: number | string) =>
    apiFetch<void>(tv(id), { method: 'DELETE' }),

  import: (file: File) => {
    const form = new FormData()
    form.append('archivo', file)
    return apiFetch<ImportResult>('/api/televisores/importar/', {
      method: 'POST',
      body: form,
    })
  },

  // --- Estado + sincronización con el portal remoto (segundo plano) ---
  // Guarda el estado local y lanza el job de sincronización. Devuelve el job.
  setEstado: (id: number | string, inhabilitar: boolean) =>
    apiFetch<SyncLaunch>(tv(id, 'estado/'), {
      method: 'POST',
      body: JSON.stringify({ inhabilitar }),
    }),

  // Progreso del job (polling).
  syncStatus: (id: number | string, jobId: number) =>
    apiFetch<SyncStatus>(tv(id, `sync/${jobId}/`)),

  // Histórico de cambios de estado.
  historial: (id: number | string) =>
    apiFetch<SyncJobRecord[]>(tv(id, 'historial/')),

  // --- Enrolar Estado (masivo) ---
  enrolarEstado: (file: File) => {
    const form = new FormData()
    form.append('archivo', file)
    return apiFetch<EnrolarEstadoResult>('/api/televisores/enrolar-estado/', {
      method: 'POST',
      body: form,
    })
  },

  bulkStatus: (jobId: number) =>
    apiFetch<BulkSyncStatus>(`/api/televisores/enrolar-estado/${jobId}/`),

  cancelarEnrolarEstado: (jobId: number) =>
    apiFetch<BulkSyncStatus>(`/api/televisores/enrolar-estado/${jobId}/cancelar/`, {
      method: 'POST',
    }),

  exportarEnrolarEstado: (jobId: number) =>
    apiDownload(
      `/api/televisores/enrolar-estado/${jobId}/exportar/`,
      `sincronizacion_masiva_${jobId}.xlsx`,
    ),

  // --- Validación (dry-run) ---
  validar: (id: number | string) =>
    apiFetch<ValidarResult>(tv(id, 'validar/')),

  validarMasivo: () =>
    apiFetch<{ job: number; total: number }>(
      '/api/televisores/validar-masivo/',
      { method: 'POST' },
    ),

  validarMasivoStatus: (jobId: number) =>
    apiFetch<BulkSyncStatus>(`/api/televisores/validar-masivo/${jobId}/`),

  cancelarValidarMasivo: (jobId: number) =>
    apiFetch<BulkSyncStatus>(`/api/televisores/validar-masivo/${jobId}/cancelar/`, {
      method: 'POST',
    }),

  exportarValidarMasivo: (jobId: number) =>
    apiDownload(
      `/api/televisores/validar-masivo/${jobId}/exportar/`,
      `validacion_masiva_${jobId}.xlsx`,
    ),

  // --- Registros del televisor (sección "Registros" del detalle) ---
  registros: (id: number | string) =>
    apiFetch<RegistrosResumen>(tv(id, 'registros/')),

  sincronizacionesDeTV: (id: number | string, page = 1) =>
    apiFetch<Paginated<SincronizacionRow>>(
      tv(id, 'sincronizaciones/', pageQs(page)),
    ),

  pincodesUsadosDeTV: (id: number | string, page = 1) =>
    apiFetch<Paginated<PincodeRow>>(
      tv(id, 'pincodes-usados/', pageQs(page)),
    ),

  // Exportan TODOS los registros del televisor, no la página visible.
  exportarSincronizacionesDeTV: (id: number | string) =>
    apiDownload(
      tv(id, 'exportar-sincronizaciones/'),
      'sincronizaciones.xlsx',
    ),

  exportarPincodesDeTV: (id: number | string) =>
    apiDownload(tv(id, 'exportar-pincodes/'), 'pincodes.xlsx'),

  // --- Códigos Pin ---
  pincodes: (id: number | string) =>
    apiFetch<PinCodesResponse>(tv(id, 'pincodes/')),

  // Obtiene el Código Pin de un Código de Acceso, lo marca usado y lo registra.
  usarPincode: (id: number | string, passcode: string) =>
    apiFetch<UsarPincodeResult>(tv(id, 'pincodes/usar/'), {
      method: 'POST',
      body: JSON.stringify({ passcode }),
    }),

  // --- Exportaciones a Excel ---
  exportarSincronizaciones: (filtro: RangoFiltro = {}) =>
    apiDownload(
      `/api/televisores/exportar-sincronizaciones/${queryRango(filtro)}`,
      'sincronizaciones.xlsx',
    ),

  // Se manda el mismo rango que filtra la tabla: el Excel contiene exactamente
  // las filas que el usuario está viendo.
  exportarPincodes: (filtro: RangoFiltro = {}) =>
    apiDownload(
      `/api/televisores/exportar-pincodes/${queryRango(filtro)}`,
      'pincodes.xlsx',
    ),

  // --- Plantillas Excel ---
  plantillaTelevisores: () =>
    apiDownload(
      '/api/televisores/plantilla-televisores/',
      'plantilla_televisores.xlsx',
    ),

  plantillaEstados: () =>
    apiDownload('/api/televisores/plantilla-estados/', 'plantilla_estados.xlsx'),
}
