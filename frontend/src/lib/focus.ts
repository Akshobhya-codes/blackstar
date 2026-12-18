import type { GeoAsset, Registry, TrackedItem } from '../types'

export interface FocusScope {
  assets: GeoAsset[]
  instruments: string[]
  states: string[]
  commodities: string[]
  orbitalAsset: GeoAsset | null
}

const EMPTY: FocusScope = { assets: [], instruments: [], states: [], commodities: [], orbitalAsset: null }

const uniq = <T,>(xs: T[]) => Array.from(new Set(xs))

/** Derive everything a tracked item touches, purely from the registry served by the backend. */
export function scopeOf(t: TrackedItem | null, reg: Registry | null): FocusScope {
  if (!t || !reg) return EMPTY
  const instSet = new Set(reg.instruments.map((i) => i.symbol))
  const commInst = (c: string) => reg.commodities[c]?.instruments ?? []
  let assets: GeoAsset[] = []
  let commodities: string[] = []
  let instruments: string[] = []
  let states: string[] = []

  switch (t.kind) {
    case 'asset': {
      const a = reg.assets.find((x) => x.id === t.ref)
      if (a) {
        assets = [a]
        commodities = a.commodities
        states = [a.state]
        instruments = [...a.tickers, ...a.commodities.flatMap(commInst)]
      }
      break
    }
    case 'instrument': {
      const i = reg.instruments.find((x) => x.symbol === t.ref)
      if (i) {
        instruments = [i.symbol, ...(i.proxy_for ? [i.proxy_for] : [])]
        commodities = i.commodities
        assets = reg.assets.filter(
          (a) => a.tickers.includes(i.symbol) || a.commodities.some((c) => i.commodities.includes(c)),
        )
        states = uniq(assets.map((a) => a.state))
      }
      break
    }
    case 'region': {
      const r = reg.regions.find((x) => x.id === t.ref)
      if (r) {
        states = r.states
        assets = reg.assets.filter((a) => a.region === r.id)
        commodities = uniq(assets.flatMap((a) => a.commodities))
        instruments = commodities.flatMap(commInst)
      }
      break
    }
    case 'commodity': {
      commodities = [t.ref]
      instruments = commInst(t.ref)
      assets = reg.assets.filter((a) => a.commodities.includes(t.ref))
      states = uniq(assets.map((a) => a.state))
      break
    }
    case 'theme':
      break
  }
  instruments = uniq(instruments).filter((s) => instSet.has(s))
  const orbitalAsset =
    assets.find((a) => a.type === 'oil_storage') ?? (assets.length === 1 && assets[0].bbox ? assets[0] : null)
  return { assets, instruments, states: uniq(states), commodities: uniq(commodities), orbitalAsset }
}

export const STATE_NAME_TO_CODE: Record<string, string> = {
  Alabama: 'AL', Alaska: 'AK', Arizona: 'AZ', Arkansas: 'AR', California: 'CA', Colorado: 'CO', Connecticut: 'CT',
  Delaware: 'DE', 'District of Columbia': 'DC', Florida: 'FL', Georgia: 'GA', Hawaii: 'HI', Idaho: 'ID',
  Illinois: 'IL', Indiana: 'IN', Iowa: 'IA', Kansas: 'KS', Kentucky: 'KY', Louisiana: 'LA', Maine: 'ME',
  Maryland: 'MD', Massachusetts: 'MA', Michigan: 'MI', Minnesota: 'MN', Mississippi: 'MS', Missouri: 'MO',
  Montana: 'MT', Nebraska: 'NE', Nevada: 'NV', 'New Hampshire': 'NH', 'New Jersey': 'NJ', 'New Mexico': 'NM',
  'New York': 'NY', 'North Carolina': 'NC', 'North Dakota': 'ND', Ohio: 'OH', Oklahoma: 'OK', Oregon: 'OR',
  Pennsylvania: 'PA', 'Rhode Island': 'RI', 'South Carolina': 'SC', 'South Dakota': 'SD', Tennessee: 'TN',
  Texas: 'TX', Utah: 'UT', Vermont: 'VT', Virginia: 'VA', Washington: 'WA', 'West Virginia': 'WV',
  Wisconsin: 'WI', Wyoming: 'WY', 'Puerto Rico': 'PR',
}

export const ASSET_COLORS: Record<string, string> = {
  oil_storage: '#ff9f1c', refinery: '#ff5c5c', port: '#4cc9f0', lng_terminal: '#b392f0', pipeline_hub: '#ffd166',
  gas_hub: '#c77dff', power_plant: '#3ddc97', grid_region: '#3ddc97', mine: '#c9a227', agriculture: '#8ac926',
  renewable: '#80ffdb', rail_hub: '#adb5bd', data_center: '#48cae4',
}
