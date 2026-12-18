import { FUNCTIONS } from './CommandLine'

export function HelpView() {
  return (
    <div>
      <div className="sec">Functions</div>
      <div className="help">
        {FUNCTIONS.map((f) => <div key={f.code}><b>{f.code}</b>{f.desc}</div>)}
      </div>
      <div className="sec">Targets</div>
      <div className="help">
        <div><b>&lt;ASSET&gt; &lt;GO&gt;</b>Track + focus an asset, e.g. CUSHING_OK</div>
        <div><b>&lt;SYMBOL&gt; &lt;GO&gt;</b>Track + focus an instrument, e.g. CL, BTC, XLE</div>
        <div><b>&lt;REGION&gt; &lt;GO&gt;</b>e.g. GULF_COAST</div>
        <div><b>&lt;COMMODITY&gt; &lt;GO&gt;</b>e.g. NATGAS, CRUDE_WTI</div>
        <div><b>&lt;TARGET&gt; ORCL</b>Track, focus and run the Oracle</div>
        <div><b>&lt;TARGET&gt; ORB</b>Track, focus and open orbital workspace</div>
        <div><b>anything else</b>Tracked as a free-text theme (news search)</div>
        <div><b>TAB / ↑↓ / ESC</b>Autocomplete navigation</div>
      </div>
      <div className="sec">Provenance badges</div>
      <div className="help">
        <div><b className="up">LIVE</b>fetched from provider just now</div>
        <div><b className="warn">DELAYED</b>provider data is inherently delayed (e.g. weekly EIA)</div>
        <div><b style={{ color: 'var(--violet)' }}>CACHED</b>served from cache after a failed refresh</div>
        <div><b className="down">FIXTURE</b>test fixture — never production data</div>
      </div>
    </div>
  )
}
