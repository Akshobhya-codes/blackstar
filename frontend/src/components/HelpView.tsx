import { FUNCTIONS } from './CommandLine'

export function HelpView() {
  return (
    <div>
      <div className="sec">Quick start (no finance background needed)</div>
      <div className="help" style={{ columns: 1, fontSize: 12.5, lineHeight: 1.6 }}>
        <div><b>1 · Pick something</b>Click an item in TRACKED on the left (e.g. Cushing Hub tank farms), or type a name in the top bar and press Enter.</div>
        <div><b>2 · Watch it work</b>If there's no fresh analysis, our AI team starts automatically. The green bar at the bottom and section 5 show them working live (~1 min).</div>
        <div><b>3 · Read the call</b>The blue banner says it in plain English. Section 1: BULLISH = price likely up, BEARISH = down. HOW SURE is the confidence; below 60% we never trade.</div>
        <div><b>4 · Check the proof</b>Section 2 lists every source with a link. Section 3 shows satellite photos of oil tanks (green ring = measured tank, number = % full).</div>
        <div><b>5 · Ask</b>Press ASK BLACKSTAR (bottom right): "summarize this", "explain like I'm new", "track Bitcoin and run it".</div>
        <div><b>6 · Track more</b>Use + TRACK on the left (asset, instrument, region, commodity or any free-text theme). The badge next to each item shows its latest call.</div>
        <div><b>Safety</b>Trades are paper/testnet only, capped, and wait for your approval in EXEC.</div>
      </div>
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
