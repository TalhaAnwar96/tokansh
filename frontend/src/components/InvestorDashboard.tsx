import {useState} from 'react';
import {ArrowRight} from 'lucide-react';
import {Link} from 'react-router-dom';
import {Area, CartesianGrid, Cell, ComposedChart, Legend, Line, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis} from 'recharts';
import {useApi, useApp} from '../app/context';
import {route} from '../api/contracts';
import type {Listing, Page, Portfolio, PortfolioHistory} from '../api/contracts';
import {inr, integer, toPaise, when} from '../lib/format';
import {propertyImageFor} from '../demo/propertyImages';
import {Card, EmptyState} from './ui/card';
import {Button} from './ui/button';
import {Loading, QueryError, Source} from './ui/status';

// Categorical palette validated on the premium dark surface #111925 (adjacent pairs: CVD ΔE ≥ 10.1,
// normal-vision ΔE ≥ 21.1, every slot ≥ 3:1). Assigned in fixed order to entities sorted by name,
// so a colour always follows the same sector or asset class.
const SERIES = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'];
const SURFACE = '#111925', GRID = '#2B3647', INK = '#D7DCE4', MUTED = '#A5AFBD';
const tooltipStyle = {contentStyle: {background: '#192331', border: '1px solid #2B3647', borderRadius: 8, color: INK},
  labelStyle: {color: INK, fontWeight: 600}, itemStyle: {color: INK}};

/** Rupees as a plain number for chart geometry only. Displayed figures use the exact strings. */
const chartRupees = (amount: string | null | undefined) => Number(toPaise(amount) ?? 0n) / 100;
const label = (value: string) => value.replaceAll('_', ' ').toLowerCase().replace(/^\w/, c => c.toUpperCase());

type Slice = {name: string; value: number; amount: string; color: string};

function slices(groups: Map<string, bigint>): Slice[] {
  const named = [...groups.entries()].filter(([, v]) => v > 0n).sort(([a], [b]) => a.localeCompare(b));
  const top = named.slice(0, SERIES.length - 1);
  const rest = named.slice(SERIES.length - 1).reduce((s, [, v]) => s + v, 0n);
  const all = rest > 0n ? [...top, ['Other', rest] as [string, bigint]] : named.slice(0, SERIES.length);
  return all.map(([name, paise], i) => {
    const amount = (paise / 100n).toString() + '.' + (paise % 100n).toString().padStart(2, '0');
    return {name, value: Number(paise) / 100, amount, color: SERIES[i]};
  });
}

function Allocation({pf}: {pf: Portfolio}) {
  const [view, setView] = useState<'sector' | 'class'>('sector');
  const groups = new Map<string, bigint>();
  if (view === 'sector') {
    for (const h of pf.ansh) groups.set(label(h.property_type), (groups.get(label(h.property_type)) ?? 0n) + (toPaise(h.illustrative_value) ?? 0n));
  } else {
    groups.set('ANSH (DRUNIX)', toPaise(pf.summary.ansh.illustrative_value) ?? 0n);
    groups.set('REIT (simulated, separate)', toPaise(pf.summary.reit.illustrative_market_value) ?? 0n);
  }
  const data = slices(groups);
  const total = data.reduce((s, d) => s + (toPaise(d.amount) ?? 0n), 0n);
  const pct = (d: Slice) => total > 0n ? Number((toPaise(d.amount)! * 1000n) / total) / 10 : 0;
  return <Card title="Portfolio allocation" description={view === 'sector' ? 'ANSH by property type · illustrative values (simulated)' : 'ANSH and REIT are separate asset classes · illustrative values'}>
    <div className="mb-3 flex gap-2" role="tablist" aria-label="Allocation view">
      <button type="button" role="tab" aria-selected={view === 'sector'} className={'allocation-tab ' + (view === 'sector' ? 'is-active' : '')} onClick={() => setView('sector')}>By sector</button>
      <button type="button" role="tab" aria-selected={view === 'class'} className={'allocation-tab ' + (view === 'class' ? 'is-active' : '')} onClick={() => setView('class')}>By asset class</button>
    </div>
    {!data.length ? <EmptyState title="Nothing to allocate yet" description="Holdings appear after a committed purchase."/> : <>
      <div role="img" aria-label={'Allocation: ' + data.map(d => `${d.name} ${pct(d)}%`).join(', ')}>
        <ResponsiveContainer width="100%" height={190}>
          <PieChart>
            <Pie data={data} dataKey="value" nameKey="name" innerRadius="58%" outerRadius="88%" stroke={SURFACE} strokeWidth={2} isAnimationActive={false}>
              {data.map(d => <Cell key={d.name} fill={d.color}/>)}
            </Pie>
            <Tooltip {...tooltipStyle} formatter={(_, name, item) => [inr((item?.payload as Slice).amount), String(name)]}/>
          </PieChart>
        </ResponsiveContainer>
      </div>
      <table className="mt-2 w-full text-xs"><tbody>{data.map(d => <tr key={d.name} className="border-b border-slate-200 last:border-0">
        <td className="py-1.5"><span className="mr-2 inline-block h-2.5 w-2.5 rounded-sm align-middle" style={{background: d.color}} aria-hidden/>{d.name}</td>
        <td className="money py-1.5 text-right">{inr(d.amount)}</td><td className="money w-14 py-1.5 text-right">{pct(d)}%</td></tr>)}</tbody></table>
    </>}
  </Card>;
}

function ValueOverTime({userId}: {userId: string}) {
  const h = useApi<PortfolioHistory>(`${route.portfolios}/${userId}/history`);
  const points = (h.data?.points ?? []).map((p, i) => ({...p, i, value: chartRupees(p.illustrative_value), cost: chartRupees(p.cost_basis)}));
  return <Card title="Holdings value over time" description="After each committed DRUNIX operation · priced at today's simulated illustrative unit values"
    action={<Source value="DRUNIX_PROJECTION"/>}>
    {h.isLoading ? <Loading/> : h.error ? <QueryError error={h.error}/> : !points.length
      ? <EmptyState title="No history yet" description="Each committed purchase or transfer adds a point."/> :
      <div className="premium-chart" role="img" aria-label={`Holdings value rose to ${inr(points.at(-1)!.illustrative_value)} over ${points.length} committed operations`}>
        <ResponsiveContainer width="100%" height={230}>
          <ComposedChart data={points} margin={{top: 8, right: 12, bottom: 0, left: 4}}>
            <defs><linearGradient id="valueFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={SERIES[0]} stopOpacity={0.35}/><stop offset="100%" stopColor={SERIES[0]} stopOpacity={0.02}/></linearGradient></defs>
            <CartesianGrid vertical={false} stroke={GRID}/>
            <XAxis dataKey="i" tick={{fontSize: 10, fill: MUTED}} axisLine={false} tickLine={false} tickFormatter={i => `#${Number(i) + 1}`}/>
            <YAxis tick={{fontSize: 10, fill: MUTED}} axisLine={false} tickLine={false} width={78} tickFormatter={v => inr(String(Math.round(Number(v))), true).replace('.00 ', ' ')}/>
            <Tooltip {...tooltipStyle} labelFormatter={i => { const p = points[Number(i)]; return p ? `${when(p.at)} · ${integer(p.owned_units)} ANSH` : ''; }}
              formatter={(_, name, item) => { const p = item?.payload as typeof points[number]; return [inr(name === 'value' ? p.illustrative_value : p.cost_basis), name === 'value' ? 'Illustrative value' : 'Cost basis']; }}/>
            <Legend wrapperStyle={{fontSize: 12, color: INK}} formatter={v => <span style={{color: INK}}>{v === 'value' ? 'Illustrative value (simulated)' : 'Cost basis'}</span>}/>
            <Area type="monotone" dataKey="value" stroke={SERIES[0]} strokeWidth={2} fill="url(#valueFill)" dot={{r: 3, fill: SERIES[0], stroke: SURFACE, strokeWidth: 2}} isAnimationActive={false}/>
            <Line type="monotone" dataKey="cost" stroke={SERIES[1]} strokeWidth={2} dot={{r: 3, fill: SERIES[1], stroke: SURFACE, strokeWidth: 2}} isAnimationActive={false}/>
          </ComposedChart>
        </ResponsiveContainer>
      </div>}
  </Card>;
}

function Opportunities() {
  const listings = useApi<Page<Listing>>(route.listings + '?page_size=100');
  const items = (listings.data?.items ?? []).filter(l => l.remaining_quantity > 0).slice(0, 6);
  return <Card title="Investment opportunities" description="Open ANSH listings · synthetic properties"
    action={<Button asChild size="sm" variant="ghost"><Link to="/marketplace">View all <ArrowRight size={14}/></Link></Button>}>
    {listings.isLoading ? <Loading/> : listings.error ? <QueryError error={listings.error}/> : !items.length
      ? <EmptyState title="No open listings" description="Listings appear after an issuer lists issued ANSH."/> :
      <div className="dashboard-opportunities">{items.map(l => <article key={l.id} className="dashboard-opportunity">
        <img className="property-opportunity-image" src={propertyImageFor({symbol: l.ansh_symbol, name: l.property.name})} alt="" loading="lazy"/>
        <div className="opportunity-body">
          <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">{l.ansh_symbol} · {label(l.property.property_type)}</p>
          <h3 className="mt-1 truncate">{l.property.name}</h3>
          <p className="mt-1 text-xs text-slate-500">{l.property.city}{l.property.size_description ? ' · ' + l.property.size_description : ''}</p>
          <dl className="mt-3 grid grid-cols-2 gap-2 text-xs">
            <div><dt className="text-slate-500">Price / ANSH</dt><dd className="font-financial font-semibold">{inr(l.unit_price)}</dd></div>
            <div><dt className="text-slate-500">Available</dt><dd className="font-financial font-semibold">{integer(l.remaining_quantity)}</dd></div>
          </dl>
          {l.property.risk_profile && <p className="mt-2 line-clamp-2 text-[11px] text-slate-500" title={l.property.risk_profile}>Risk: {l.property.risk_profile}</p>}
        </div>
      </article>)}</div>}
  </Card>;
}

/** Investor dashboard (adopted from main's design): real API data only, simulated values labelled. */
export function InvestorDashboard({pf}: {pf: Portfolio | undefined}) {
  const {session} = useApp();
  if (!session) return null;
  return <div className="mt-5 grid gap-5">
    <div className="grid gap-5 xl:grid-cols-[1.6fr_1fr]">
      <ValueOverTime userId={session.userId}/>
      {pf ? <Allocation pf={pf}/> : <Card title="Portfolio allocation"><Loading/></Card>}
    </div>
    <Opportunities/>
  </div>;
}
