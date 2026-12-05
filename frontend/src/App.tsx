import {useState} from 'react';
import {Navigate,Outlet,Route,Routes,useNavigate} from 'react-router-dom';
import type {ReactNode} from 'react';
import {ArrowRight,Building2,LockKeyhole,ShieldCheck} from 'lucide-react';
import {useApp} from './app/context';
import type {Role} from './demo/scenario';
import type {AuthRole} from './api/client';
import {workspaceRoles as roleOptions,landing} from './app/workspace';
import {DemoWallet,Activity,PropertyWorkspace,PortfolioWorkspace} from './pages/Workspace';
import {Shell} from './components/Shell';
import {Button} from './components/ui/button';
import {Card} from './components/ui/card';
import {PreviewWarning} from './components/ui/status';
import {Overview,Portfolio} from './pages/Overview';
import {Registry,Issuance,Marketplace} from './pages/RealEstate';
import {Collateral,Lending} from './pages/Finance';
import {Distributions,Audit,Intelligence,System} from './pages/Supporting';
import {LenderDashboard,LoanPortfolio} from './pages/Lender';

/** UI navigation only. Production identity and authorization belong to Python APIs. */
function RequireDemoSession(){
 const {demoSession,authStatus}=useApp();
 if(authStatus==='loading')return <main className="premium-app flex min-h-screen items-center justify-center text-sm text-slate-500">Validating session…</main>;
 return demoSession&&authStatus==='authenticated'?<Outlet/>:<Navigate to="/login" replace/>;
}
function Guard({roles,children}:{roles:Role[];children:ReactNode}){
 const {role}=useApp();
 return roles.includes(role)?<>{children}</>:<Navigate to={landing(role)} replace/>;
}
function Login(){
 const {demoSession,role,login,mode,authError}=useApp();
 const [selectedRole,setSelectedRole]=useState<AuthRole>(role==='LENDER'?'LENDER':'INVESTOR');
 const [username,setUsername]=useState('Meera');
 const [lenderId,setLenderId]=useState('axim-bank');
 const [password,setPassword]=useState('TokANSH@123');
 const [error,setError]=useState('');
 const [busy,setBusy]=useState(false);
 const navigate=useNavigate();
 if(demoSession)return <Navigate to={landing(role)} replace/>;
 const lenders=[['axim-bank','Axim Bank'],['real-finance','Real Finance'],['horizon-credit','Horizon Credit']] as const;
 async function enter(event:React.FormEvent<HTMLFormElement>){
  event.preventDefault();
  setError('');setBusy(true);
  try{await login(selectedRole==='INVESTOR'?username:lenderId,password,selectedRole);navigate(landing(selectedRole),{replace:true});}
  catch(value){setError(value instanceof Error?value.message:'Unable to sign in to the workspace.');}
  finally{setBusy(false);}
 }
 return <main className="premium-app login-surface grid min-h-screen grid-cols-1 lg:grid-cols-[.9fr_1.1fr]">
  <section className="login-surface flex min-h-[290px] flex-col justify-between px-7 py-8 text-white sm:px-10 lg:min-h-screen lg:px-14 lg:py-12">
   <div className="flex items-center gap-3"><img className="login-logo" src="/images/tokansh-logo.png" alt="TokANSH" /></div>
   <div className="max-w-lg py-8 lg:py-20"><p className="text-xs font-bold uppercase tracking-[.18em] text-blue-200">DRUNIX Hackathon 2026</p>
    <h1 className="mt-5 text-3xl font-extrabold leading-tight text-white sm:text-4xl lg:text-5xl">Unlocking Real Estate,<br/><span className="text-blue-200">One Ansh at a Time.</span></h1>
    <p className="mt-5 max-w-md text-sm leading-7 text-blue-100/80">A professional workspace for fractional real estate interests, portfolio visibility, issuance, collateral and lifecycle tracking.</p>
    <div className="mt-9 grid gap-4 text-sm text-blue-100/90"><div className="flex items-center gap-3"><Building2 size={18} className="text-blue-200"/> Property and ANSH lifecycle</div><div className="flex items-center gap-3"><ShieldCheck size={18} className="text-blue-200"/> Distinct transaction and ledger states</div><div className="flex items-center gap-3"><LockKeyhole size={18} className="text-blue-200"/> Institution-ready role experiences</div></div>
   </div>
   <p className="text-xs text-blue-100/60">{mode==='preview'?'Illustrative workspace · No real payments or ledger operations':'DRUNIX-backed ownership observations · illustrative financial workflows'}</p>
  </section>
  <section className="login-surface flex items-center justify-center px-5 py-9 sm:px-8 lg:p-12">
   <div className="w-full max-w-[470px]">
    <div className="mb-8 flex items-center justify-end gap-2"><button type="button" className="premium-button rounded-lg bg-[#102B4E] px-4 py-2 text-xs font-bold text-white" aria-current="page">Login</button><button type="button" className="premium-button rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-bold text-[#102B4E]" onClick={()=>{}}>Register</button></div>
    <p className="gold-kicker mb-2">TokANSH / Account Access</p>
    <h2 className="text-2xl font-extrabold text-[#102B4E]">Sign in to your workspace</h2>
    <p className="mb-7 mt-2 text-sm leading-6 text-slate-500">Choose an account to access the approved investment workflows.</p>
    <Card className="login-panel">
     <form onSubmit={enter}>
      <fieldset className="space-y-3"><legend className="mb-3 text-sm font-bold text-[#102B4E]">Choose an account</legend>
       {roleOptions.map(item=><label key={item.role} className={'login-role-option flex cursor-pointer items-start gap-3 rounded-lg border p-4 transition-colors '+(selectedRole===item.role?'is-selected':'')}>
        <input className="mt-1 accent-[#1769AA]" type="radio" name="demo-role" value={item.role} checked={selectedRole===item.role} onChange={()=>setSelectedRole(item.role)}/>
        <span><strong className="text-sm text-[#102B4E]">{item.label}</strong><span className="mt-1 block text-xs leading-5 text-slate-500">{item.description}</span></span>
       </label>)}
      </fieldset>
      <div className="mt-5 space-y-4">
       {selectedRole==='INVESTOR'?<label className="block text-sm font-semibold text-[#102B4E]">Investor username<input className="mt-2 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm font-normal outline-none focus:border-[#1769AA]" value={username} onChange={e=>setUsername(e.target.value)} placeholder="Meera or Aarav" autoComplete="username" required/></label>:<label className="block text-sm font-semibold text-[#102B4E]">Lender organization<select className="mt-2 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm font-normal outline-none focus:border-[#1769AA]" value={lenderId} onChange={e=>setLenderId(e.target.value)}>{lenders.map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label>}
       <label className="block text-sm font-semibold text-[#102B4E]">Password<input className="mt-2 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm font-normal outline-none focus:border-[#1769AA]" type="password" value={password} onChange={e=>setPassword(e.target.value)} autoComplete="current-password" required/></label>
      </div>
      {error&&<p className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800" role="alert">{error}</p>}
      {authError!==null&&authError!==undefined&&!error&&<p className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800" role="alert">Your previous session could not be restored. Please sign in again.</p>}
      <Button type="submit" className="mt-5 w-full" disabled={busy}>{busy?'Signing in…':'Open workspace'} {!busy&&<ArrowRight size={17}/>}</Button>
     </form>
    </Card>
    <div className="mt-5"><PreviewWarning compact connected={mode==='real'}/></div>
    <p className="mt-4 text-center text-xs leading-5 text-slate-500">No real lending, payments or bank settlement are performed.</p>
   </div>
  </section>
 </main>;
}
export default function App(){
 return <Routes>
  <Route path="/login" element={<Login/>}/>
  <Route element={<RequireDemoSession/>}>
   <Route element={<Shell/>}>
    <Route path="/overview" element={<Overview/>}/>
    <Route path="/wallet" element={<Guard roles={['INVESTOR']}><DemoWallet/></Guard>}/>
    <Route path="/properties" element={<Guard roles={['INVESTOR']}><PropertyWorkspace/></Guard>}/>
    <Route path="/registry" element={<Guard roles={['INVESTOR']}><Registry/></Guard>}/>
    <Route path="/issuance" element={<Guard roles={['INVESTOR']}><Issuance/></Guard>}/>
    <Route path="/marketplace" element={<Guard roles={['ISSUER','INVESTOR']}><Marketplace/></Guard>}/>
    <Route path="/portfolio" element={<Guard roles={['INVESTOR']}><PortfolioWorkspace/></Guard>}/>
    <Route path="/transactions" element={<Activity/>}/>
    <Route path="/lender-dashboard" element={<Guard roles={['LENDER']}><LenderDashboard/></Guard>}/>
    <Route path="/lender-portfolio" element={<Guard roles={['LENDER']}><LoanPortfolio/></Guard>}/>
    <Route path="/intelligence" element={<Guard roles={['ISSUER','INVESTOR']}><Intelligence/></Guard>}/>
    <Route path="/collateral" element={<Guard roles={['INVESTOR','LENDER']}><Collateral/></Guard>}/>
    <Route path="/lending" element={<Guard roles={['INVESTOR','LENDER']}><Lending/></Guard>}/>
    <Route path="/distributions" element={<Guard roles={['ISSUER','INVESTOR']}><Distributions/></Guard>}/>
    <Route path="/audit" element={<Guard roles={['ISSUER','LENDER']}><Audit/></Guard>}/>
    <Route path="/system" element={<System/>}/>
   </Route>
  </Route>
  <Route path="*" element={<Navigate to="/login" replace/>}/>
 </Routes>;
}
