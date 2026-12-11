'use strict';

// La página se sirve desde la misma API (http://localhost:8000/), por eso API_BASE = ''.
// Si se sirve desde otro origen, poner aquí la URL de la API (tiene CORS habilitado).
const API_BASE = '';
const INTERVALO_VIVO_MS = 15000;

const COLOR_RESOLUCION = {
  'NO CAMBIAR': '#4575b4',
  CAMBIAR: '#f46d43',
  VERIFICAR: '#762a83',
};
const COLOR_CLASE = { gris: '#9e9e9e', rojo: '#d73027', amarillo: '#fee08b', verde: '#1a9850' };
const VACIO = { type: 'FeatureCollection', features: [] };

const selector = document.getElementById('selector-lote');
const mensaje = document.getElementById('mensaje');
let grafica = null;
let lotesConocidos = [];
let encuadrado = false;

const mapa = new maplibregl.Map({
  container: 'mapa',
  style: {
    version: 8,
    sources: {
      osm: {
        type: 'raster',
        tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
        tileSize: 256,
        attribution: '&copy; colaboradores de OpenStreetMap',
      },
    },
    layers: [{ id: 'osm', type: 'raster', source: 'osm' }],
  },
  center: [-106.08, 28.64],
  zoom: 12,
});
mapa.addControl(new maplibregl.NavigationControl(), 'top-left');

// ------------------------------------------------------------------ utilidades
async function obtenerJSON(ruta) {
  const respuesta = await fetch(`${API_BASE}${ruta}`);
  if (!respuesta.ok) {
    let detalle = `HTTP ${respuesta.status}`;
    try {
      const cuerpo = await respuesta.json();
      detalle = cuerpo.error ?? JSON.stringify(cuerpo.detail ?? cuerpo);
    } catch {
      // cuerpo no JSON: se conserva el código HTTP
    }
    throw new Error(`${ruta}: ${detalle}`);
  }
  return respuesta.json();
}

function mostrarError(error) {
  mensaje.textContent = `Error: ${error.message}`;
}

function limpiarError() {
  mensaje.textContent = '';
}

function formatoPct(valor) {
  return `${Number(valor).toFixed(1)} %`;
}

// ------------------------------------------------------------------ capas
function agregarCapas() {
  mapa.addSource('bged', { type: 'geojson', data: VACIO });
  mapa.addSource('ref', { type: 'geojson', data: VACIO });
  mapa.addSource('secciones', { type: 'geojson', data: VACIO });

  mapa.addLayer({
    id: 'bged-relleno',
    type: 'fill',
    source: 'bged',
    paint: {
      'fill-color': [
        'match',
        ['coalesce', ['get', 'resolucion'], ''],
        'NO CAMBIAR', COLOR_RESOLUCION['NO CAMBIAR'],
        'CAMBIAR', COLOR_RESOLUCION.CAMBIAR,
        'VERIFICAR', COLOR_RESOLUCION.VERIFICAR,
        'rgba(0,0,0,0)',
      ],
      // Sin dictamen: opacidad 0 (sin relleno), pero sigue siendo cliqueable.
      'fill-opacity': ['case', ['==', ['coalesce', ['get', 'resolucion'], ''], ''], 0, 0.65],
    },
  });
  mapa.addLayer({
    id: 'bged-contorno',
    type: 'line',
    source: 'bged',
    paint: { 'line-color': '#2166ac', 'line-width': 1.2 },
  });
  // Relleno invisible sólo para poder hacer clic dentro de las manzanas de referencia.
  mapa.addLayer({
    id: 'ref-clic',
    type: 'fill',
    source: 'ref',
    paint: { 'fill-color': '#000000', 'fill-opacity': 0 },
  });
  mapa.addLayer({
    id: 'ref-contorno',
    type: 'line',
    source: 'ref',
    paint: { 'line-color': '#b2182b', 'line-width': 1.2, 'line-dasharray': [3, 2] },
  });
  mapa.addLayer({
    id: 'secciones-punto',
    type: 'circle',
    source: 'secciones',
    paint: {
      'circle-radius': 7,
      'circle-color': [
        'match',
        ['get', 'clase'],
        'gris', COLOR_CLASE.gris,
        'rojo', COLOR_CLASE.rojo,
        'amarillo', COLOR_CLASE.amarillo,
        'verde', COLOR_CLASE.verde,
        '#000000',
      ],
      'circle-stroke-color': '#333333',
      'circle-stroke-width': 1,
    },
  });
}

const GRUPOS_CAPAS = {
  'capa-bged': ['bged-relleno', 'bged-contorno'],
  'capa-ref': ['ref-clic', 'ref-contorno'],
  'capa-secciones': ['secciones-punto'],
};

function conectarInterruptores() {
  Object.entries(GRUPOS_CAPAS).forEach(([idCasilla, capas]) => {
    const casilla = document.getElementById(idCasilla);
    casilla.addEventListener('change', () => {
      const visibilidad = casilla.checked ? 'visible' : 'none';
      capas.forEach((capa) => mapa.setLayoutProperty(capa, 'visibility', visibilidad));
    });
  });
}

// ------------------------------------------------------------------ popups seguros
// Todo el contenido se inserta con textContent: nada de los datos se interpreta como HTML.
function bloquePropiedades(titulo, propiedades) {
  const fragmento = document.createDocumentFragment();
  const encabezado = document.createElement('h4');
  encabezado.textContent = titulo;
  const lista = document.createElement('dl');
  Object.entries(propiedades).forEach(([clave, valor]) => {
    const dt = document.createElement('dt');
    dt.textContent = clave;
    const dd = document.createElement('dd');
    dd.textContent = valor === null || valor === undefined ? '(sin dato)' : String(valor);
    lista.append(dt, dd);
  });
  fragmento.append(encabezado, lista);
  return fragmento;
}

const CAMPOS_MANZANA = ['entidad', 'distrito', 'seccion', 'localidad', 'manzana', 'max_dist',
  'area_discrepancia_m2', 'resolucion', 'tipo_cambio', 'observaciones'];
const CAMPOS_SECCION = ['distrito', 'seccion', 'universo', 'dictaminadas', 'pct_avance', 'clase'];

const TITULO_CAPA = {
  'secciones-punto': 'Sección',
  'bged-relleno': 'Manzana BGED',
  'ref-clic': 'Manzana de referencia',
};

function abrirPopup(evento) {
  const capasActivas = Object.keys(TITULO_CAPA).filter((capa) => mapa.getLayer(capa)
    && mapa.getLayoutProperty(capa, 'visibility') !== 'none');
  const elementos = mapa.queryRenderedFeatures(evento.point, { layers: capasActivas });
  if (elementos.length === 0) return;

  const contenedor = document.createElement('div');
  contenedor.className = 'popup';
  const vistos = new Set();
  elementos.forEach((f) => {
    const clave = `${f.layer.id}|${JSON.stringify(f.properties)}`;
    if (vistos.has(clave)) return;
    vistos.add(clave);
    // MapLibre omite las propiedades nulas; se restituyen para mostrar todas.
    const campos = f.layer.id === 'secciones-punto' ? CAMPOS_SECCION : CAMPOS_MANZANA;
    const base = Object.fromEntries(campos.map((c) => [c, null]));
    contenedor.append(bloquePropiedades(TITULO_CAPA[f.layer.id], { ...base, ...f.properties }));
  });
  new maplibregl.Popup({ maxWidth: '340px' })
    .setLngLat(evento.lngLat)
    .setDOMContent(contenedor)
    .addTo(mapa);
}

function conectarPopups() {
  mapa.on('click', abrirPopup);
  Object.keys(TITULO_CAPA).forEach((capa) => {
    mapa.on('mouseenter', capa, () => { mapa.getCanvas().style.cursor = 'pointer'; });
    mapa.on('mouseleave', capa, () => { mapa.getCanvas().style.cursor = ''; });
  });
}

// ------------------------------------------------------------------ panel
function pintarResumen(avance) {
  const valores = {
    universo: avance.universo,
    dictaminadas: avance.dictaminadas,
    pct_avance: formatoPct(avance.pct_avance),
    ...avance.por_resolucion,
  };
  document.querySelectorAll('#resumen [data-campo]').forEach((celda) => {
    const valor = valores[celda.dataset.campo];
    celda.textContent = valor === undefined ? '–' : String(valor);
  });
}

function pintarGrafica(serie) {
  const etiquetas = serie.map((p) => p.hora);
  const valores = serie.map((p) => p.pct_avance);
  if (grafica) {
    grafica.data.labels = etiquetas;
    grafica.data.datasets[0].data = valores;
    grafica.update();
    return;
  }
  grafica = new Chart(document.getElementById('grafica-avance'), {
    type: 'line',
    data: {
      labels: etiquetas,
      datasets: [{
        label: '% de avance acumulado',
        data: valores,
        borderColor: '#2166ac',
        backgroundColor: 'rgba(33, 102, 172, 0.15)',
        fill: true,
        tension: 0.2,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        y: { min: 0, max: 100, title: { display: true, text: '% de avance' } },
        x: { title: { display: true, text: 'Hora de corte del lote' } },
      },
      plugins: { tooltip: { callbacks: { label: (c) => formatoPct(c.parsed.y) } } },
    },
  });
}

function encuadrar(geojson) {
  if (encuadrado || geojson.features.length === 0) return;
  const limites = new maplibregl.LngLatBounds();
  geojson.features.forEach((f) => {
    const recorrer = (coords) => {
      if (typeof coords[0] === 'number') limites.extend(coords);
      else coords.forEach(recorrer);
    };
    recorrer(f.geometry.coordinates);
  });
  mapa.fitBounds(limites, { padding: 30, duration: 0 });
  encuadrado = true;
}

async function actualizar(hasta) {
  const h = encodeURIComponent(hasta);
  const [avance, secciones, bged, ref, serie] = await Promise.all([
    obtenerJSON(`/api/avance?hasta=${h}`),
    obtenerJSON(`/api/secciones?hasta=${h}`),
    obtenerJSON(`/api/manzanas?capa=bged&hasta=${h}`),
    obtenerJSON(`/api/manzanas?capa=ref&hasta=${h}`),
    obtenerJSON(`/api/serie?hasta=${h}`),
  ]);
  pintarResumen(avance);
  mapa.getSource('secciones').setData(secciones);
  mapa.getSource('bged').setData(bged);
  mapa.getSource('ref').setData(ref);
  pintarGrafica(serie);
  encuadrar(bged);
  limpiarError();
}

// ------------------------------------------------------------------ selector y modo en vivo
function llenarSelector(lotes) {
  const opciones = lotes.map((l) => new Option(`${l.archivo} · ${l.hora} · ${l.estado}`, l.hora));
  selector.replaceChildren(...opciones);
  selector.disabled = lotes.length === 0;
  if (lotes.length === 0) selector.replaceChildren(new Option('Sin lotes cargados', ''));
}

async function revisarLotesNuevos() {
  const lotes = await obtenerJSON('/api/lotes');
  const firma = (lista) => lista.map((l) => `${l.archivo}:${l.total_leido}`).join(',');
  if (firma(lotes) === firma(lotesConocidos)) return;
  const ultimoAnterior = lotesConocidos.at(-1)?.hora;
  const seleccionado = selector.value;
  const ibaAlFinal = !seleccionado || seleccionado === ultimoAnterior;
  lotesConocidos = lotes;
  llenarSelector(lotes);
  if (lotes.length === 0) return;
  const existe = lotes.some((l) => l.hora === seleccionado);
  selector.value = ibaAlFinal || !existe ? lotes.at(-1).hora : seleccionado;
  await actualizar(selector.value);
}

mapa.on('load', async () => {
  agregarCapas();
  conectarInterruptores();
  conectarPopups();
  selector.addEventListener('change', () => {
    actualizar(selector.value).catch(mostrarError);
  });
  try {
    await revisarLotesNuevos();
  } catch (error) {
    mostrarError(error);
  }
  setInterval(() => revisarLotesNuevos().catch(mostrarError), INTERVALO_VIVO_MS);
});
