// CesiumJS 3D globe. Lazy-loaded (dynamic import) so the default 2D bundle stays small.
import { useEffect, useRef, useState } from 'react'
import {
  Cartesian2, Cartesian3, CallbackProperty, Color, Entity, ImageryLayer, Ion, JulianDate, LabelStyle,
  Rectangle, ScreenSpaceEventHandler, ScreenSpaceEventType, Terrain, TileMapServiceImageryProvider,
  VerticalOrigin, Viewer, buildModuleUrl, defined,
} from 'cesium'
import 'cesium/Build/Cesium/Widgets/widgets.css'
import type { BEvent, GeoAsset, Registry } from '../types'
import { ASSET_COLORS } from '../lib/focus'
import { fmtDateTime, pct01 } from '../lib/format'

;(window as unknown as { CESIUM_BASE_URL: string }).CESIUM_BASE_URL = CESIUM_BASE_URL

const ION_TOKEN = import.meta.env.VITE_CESIUM_ION_TOKEN
const BG = Color.fromCssColorString('#07090c')

interface Tip { x: number; y: number; lines: string[] }

export default function Globe3D(props: {
  registry: Registry | null
  events: BEvent[] | null
  focusAssets: GeoAsset[]
  onAsset: (a: GeoAsset) => void
  onEvent: (e: BEvent) => void
}) {
  const host = useRef<HTMLDivElement>(null)
  const viewerRef = useRef<Viewer | null>(null)
  const cbRef = useRef(props)
  cbRef.current = props
  const [tip, setTip] = useState<Tip | null>(null)
  const [initErr, setInitErr] = useState<string | null>(null)

  // --- create viewer once
  useEffect(() => {
    if (!host.current) return
    let viewer: Viewer
    try {
      // Never fall back to Cesium's default demo token.
      Ion.defaultAccessToken = ION_TOKEN ?? ''
      viewer = new Viewer(host.current, {
        baseLayer: ION_TOKEN
          ? ImageryLayer.fromWorldImagery({})
          : ImageryLayer.fromProviderAsync(
            TileMapServiceImageryProvider.fromUrl(buildModuleUrl('Assets/Textures/NaturalEarthII')),
            {},
          ),
        terrain: ION_TOKEN ? Terrain.fromWorldTerrain() : undefined,
        baseLayerPicker: false,
        geocoder: false,
        timeline: false,
        animation: false,
        infoBox: false,
        selectionIndicator: false,
        homeButton: false,
        sceneModePicker: false,
        navigationHelpButton: false,
        fullscreenButton: false,
        requestRenderMode: true,
      })
    } catch (e) {
      setInitErr((e as Error).message)
      return
    }
    viewerRef.current = viewer
    const scene = viewer.scene
    scene.backgroundColor = BG
    scene.globe.baseColor = Color.fromCssColorString('#0d1319')
    if (scene.skyAtmosphere) scene.skyAtmosphere.show = true
    scene.globe.enableLighting = false
    const base = viewer.imageryLayers.get(0)
    if (base && !ION_TOKEN) {
      base.brightness = 0.55
      base.saturation = 0.4
    }
    viewer.camera.setView({ destination: Rectangle.fromDegrees(-128, 22, -64, 52) })

    const handler = new ScreenSpaceEventHandler(scene.canvas)
    handler.setInputAction((m: { position: Cartesian2 }) => {
      const picked = scene.pick(m.position)
      if (!defined(picked) || !(picked.id instanceof Entity)) return
      const ent = picked.id as Entity
      const kind = ent.properties?.getValue(JulianDate.now())?.kind
      const ref = ent.properties?.getValue(JulianDate.now())?.ref
      if (kind === 'asset') {
        const a = cbRef.current.registry?.assets.find((x) => x.id === ref)
        if (a) cbRef.current.onAsset(a)
      } else if (kind === 'event') {
        const e = cbRef.current.events?.find((x) => x.id === ref)
        if (e) cbRef.current.onEvent(e)
      }
    }, ScreenSpaceEventType.LEFT_CLICK)
    handler.setInputAction((m: { endPosition: Cartesian2 }) => {
      const picked = scene.pick(m.endPosition)
      if (!defined(picked) || !(picked.id instanceof Entity)) {
        setTip(null)
        return
      }
      const lines = (picked.id as Entity).properties?.getValue(JulianDate.now())?.lines as string[] | undefined
      setTip(lines ? { x: m.endPosition.x + 12, y: m.endPosition.y + 12, lines } : null)
    }, ScreenSpaceEventType.MOUSE_MOVE)

    return () => {
      handler.destroy()
      viewer.destroy()
      viewerRef.current = null
    }
  }, [])

  // --- registry assets
  useEffect(() => {
    const v = viewerRef.current
    if (!v) return
    const added: Entity[] = []
    for (const a of props.registry?.assets ?? []) {
      const c = Color.fromCssColorString(ASSET_COLORS[a.type] ?? '#cccccc')
      added.push(v.entities.add({
        position: Cartesian3.fromDegrees(a.location.lon, a.location.lat),
        point: { pixelSize: a.type === 'oil_storage' ? 8 : 6, color: c, outlineColor: Color.BLACK, outlineWidth: 1 },
        label: {
          text: a.name, font: '10px monospace', fillColor: c, style: LabelStyle.FILL_AND_OUTLINE,
          outlineColor: Color.BLACK, outlineWidth: 2, verticalOrigin: VerticalOrigin.BOTTOM,
          pixelOffset: new Cartesian2(0, -8),
          show: new CallbackProperty(() => (v.camera.positionCartographic.height < 1_500_000), false),
        },
        properties: {
          kind: 'asset', ref: a.id,
          lines: [a.name, `${a.type} · ${a.state} · ${a.region}`, a.capacity ?? '', a.operator ?? '',
            `commodities: ${a.commodities.join(', ')}`].filter(Boolean),
        },
      }))
    }
    return () => { added.forEach((e) => v.entities.remove(e)) }
  }, [props.registry])

  // --- live events (pulsing ellipses, radius ∝ severity — a visual encoding, not a modeled impact radius)
  useEffect(() => {
    const v = viewerRef.current
    if (!v) return
    const added: Entity[] = []
    const t0 = performance.now()
    for (const e of props.events ?? []) {
      if (!e.location) continue
      const r = 8_000 + e.severity * 60_000
      const phase = Math.random() * Math.PI * 2
      const pulse = new CallbackProperty(() => {
        const k = 0.5 + 0.5 * Math.sin((performance.now() - t0) / 450 + phase)
        return Color.fromCssColorString('#ff5c5c').withAlpha(0.12 + 0.25 * k * (e.severity > 0.6 ? 1 : 0.4))
      }, false)
      added.push(v.entities.add({
        position: Cartesian3.fromDegrees(e.location.lon, e.location.lat),
        ellipse: {
          semiMajorAxis: r, semiMinorAxis: r, material: pulse as unknown as Color,
          outline: true, outlineColor: Color.fromCssColorString('#ff5c5c'), height: 0,
        },
        properties: {
          kind: 'event', ref: e.id,
          lines: [e.title, `${e.category} · severity ${pct01(e.severity)}`, `${e.source.name} · ${e.source.mode.toUpperCase()}`,
            fmtDateTime(e.occurred_at)],
        },
      }))
    }
    return () => { added.forEach((x) => v.entities.remove(x)) }
  }, [props.events])

  // --- fly to focus
  const focusKey = props.focusAssets.map((a) => a.id).join(',')
  useEffect(() => {
    const v = viewerRef.current
    if (!v || !props.focusAssets.length) return
    if (props.focusAssets.length === 1) {
      const a = props.focusAssets[0]
      v.camera.flyTo({ destination: Cartesian3.fromDegrees(a.location.lon, a.location.lat - 0.25, 45_000), duration: 1.6,
        orientation: { heading: 0, pitch: -Math.PI / 3.2, roll: 0 } })
    } else {
      const lons = props.focusAssets.map((a) => a.location.lon)
      const lats = props.focusAssets.map((a) => a.location.lat)
      const pad = 1.5
      v.camera.flyTo({
        destination: Rectangle.fromDegrees(Math.min(...lons) - pad, Math.min(...lats) - pad, Math.max(...lons) + pad, Math.max(...lats) + pad),
        duration: 1.6,
      })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusKey])

  return (
    <div className="globe-wrap">
      <div ref={host} className="globe-host" />
      {initErr && <div className="state err globe-err">3D GLOBE FAILED TO INITIALIZE · {initErr}</div>}
      <div className="globe-badge">
        {ION_TOKEN ? 'IMAGERY: Cesium ion world imagery + terrain' : 'IMAGERY: NaturalEarth II (offline) — set VITE_CESIUM_ION_TOKEN for HD'}
      </div>
      {tip && (
        <div className="map-tip" style={{ left: tip.x, top: tip.y }}>
          {tip.lines.map((l, i) => <div key={i} className={i === 0 ? 'acc' : 'dim'}>{l}</div>)}
        </div>
      )}
    </div>
  )
}
