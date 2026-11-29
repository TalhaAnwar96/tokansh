/** Demo-only browser session. This is not authentication; the backend still enforces roles. */
export type Role = 'ISSUER' | 'INVESTOR' | 'LENDER';
export type DemoSession = {role: Role; userId: string; name: string; username: string; token: string};
export const DEMO_SESSION_KEY = 'tokansh-demo-session-v2';
export type SessionStorageLike = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

export function isDemoRole(value: unknown): value is Role {
  return value === 'ISSUER' || value === 'INVESTOR' || value === 'LENDER';
}
function storage(store?: SessionStorageLike | null): SessionStorageLike | null {
  return store === undefined ? (typeof window === 'undefined' ? null : window.sessionStorage) : store;
}
export function readDemoSession(store?: SessionStorageLike | null): DemoSession | null {
  try {
    const raw = storage(store)?.getItem(DEMO_SESSION_KEY);
    if (!raw) return null;
    const value = JSON.parse(raw);
    return isDemoRole(value?.role) && typeof value.userId === 'string' && value.userId && typeof value.name === 'string'
      && typeof value.token === 'string' && value.token && typeof value.username === 'string'
      ? {role: value.role, userId: value.userId, name: value.name, username: value.username, token: value.token} : null;
  } catch {
    return null;
  }
}
export function writeDemoSession(session: DemoSession, store?: SessionStorageLike | null): void {
  try { storage(store)?.setItem(DEMO_SESSION_KEY, JSON.stringify(session)); } catch { /* in-memory state still works */ }
}
export function clearDemoSession(store?: SessionStorageLike | null): void {
  try { storage(store)?.removeItem(DEMO_SESSION_KEY); } catch { /* cleared from React state anyway */ }
}
export const roleOptions: {role: Role; label: string; description: string; usernames: {value: string; label: string}[]}[] = [
  {role: 'ISSUER', label: 'Admin / Issuer (Meera)', description: 'Property registry, approval, issuance, listings and distributions',
    usernames: [{value: 'meera', label: 'Meera'}]},
  {role: 'INVESTOR', label: 'Investor', description: 'Marketplace, portfolio, purchases, pledge, simulated loan, wallet and income',
    usernames: ['aarav', 'rohan', 'priya', 'vikram', 'ananya', 'neha', 'arjun']
      .map(value => ({value, label: value[0].toUpperCase() + value.slice(1) + (value === 'aarav' ? ' (demo script)' : ' (showcase)')}))},
  {role: 'LENDER', label: 'Lender', description: 'Simulated credit assessment, approval and disbursement for one institution',
    usernames: [{value: 'axim-bank', label: 'Axim Bank'}, {value: 'real-finance', label: 'Real Finance'},
      {value: 'horizon-credit', label: 'Horizon Credit'}]},
];
