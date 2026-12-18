import { Suspense, lazy, useState } from 'react'
import type { BEvent, GeoAsset, Registry } from '../types'
import { MapView } from './MapView'
import { Loading } from './common'

const Globe3D = lazy(() => import('./Globe3D'))

export function MapPanel(props: {
  registry: Registry | null
  events: BEvent[] | null
  focusStates: string[]
  focusAssets: GeoAsset[]
  onAsset: (a: GeoAsset) => void
  onEvent: (e: BEvent) => void
}) {
  const [mode, setMode] = useState<'2D' | '3D'>('2D')
  return (
    <div className="mapp">
      <div className="mapp-bar">
        <span className="dim">NATIONAL VIEW</span>
        <span className="sp" />
        <span className="seg">
          <button className={mode === '2D' ? 'on' : ''} onClick={() => setMode('2D')}>2D</button>
          <button className={mode === '3D' ? 'on' : ''} onClick={() => setMode('3D')}>3D</button>
        </span>
        <span className="dim tiny">{props.events?.filter((e) => e.location).length ?? 0} geolocated events · {props.registry?.assets.length ?? 0} assets</span>
      </div>
      <div className="mapp-b">
        {mode === '2D' ? (
          <MapView registry={props.registry} events={props.events} focusStates={props.focusStates}
            focusAssets={props.focusAssets.map((a) => a.id)} onAsset={props.onAsset} onEvent={props.onEvent} />
        ) : (
          <Suspense fallback={<Loading what="3D globe (CesiumJS)" />}>
            <Globe3D registry={props.registry} events={props.events} focusAssets={props.focusAssets}
              onAsset={props.onAsset} onEvent={props.onEvent} />
          </Suspense>
        )}
      </div>
    </div>
  )
}
