import { useState } from 'react';
import { adminApi } from '../lib/api';

type ImportResult = { saved: number[]; skipped: number[] };
const sample = JSON.stringify({ '10378': { mode: 'stream', url: 'https://media.example.com/your-licensed-film.mp4' } }, null, 2);

export default function BulkMovieSources({ onSaved }: { onSaved: () => void }) {
  const [raw, setRaw] = useState('');
  const [rights, setRights] = useState(false);
  const [overwrite, setOverwrite] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<ImportResult | null>(null);
  async function save() {
    setBusy(true); setError(''); setResult(null);
    try {
      const r = await adminApi.call<ImportResult>('POST', '/catalog/movie-sources/import', { json_text: raw, rights_confirmed: rights, overwrite });
      setResult(r); onSaved();
    } catch (e: any) { setError(e.message || 'Import failed'); }
    finally { setBusy(false); }
  }
  return <div className="panel"><h2>Movie Sources · JSON Import</h2><div className="pad form">
    <div className="hint">Paste up to 100 licensed movie sources keyed by TMDB ID. Sources are saved in MongoDB and apply to matching catalog movies without a restart. This does not add movies to the homepage.</div>
    <label htmlFor="bulk-movie-json">Movie sources JSON</label>
    <textarea id="bulk-movie-json" className="in" rows={8} spellCheck={false} style={{fontFamily:'monospace', resize:'vertical'}} placeholder={sample} value={raw} maxLength={250000} disabled={busy} onChange={e => {setRaw(e.target.value); setResult(null); setError(''); setRights(false);}} />
    <div className="hint">Use mode: stream for direct media, or embed for an approved HTTPS player. Paste the JSON object only, not the .env variable name.</div>
    <label><input type="checkbox" checked={overwrite} disabled={busy} onChange={e => setOverwrite(e.target.checked)} /> Replace existing manual movie sources (including disabled entries)</label>
    <label><input type="checkbox" checked={rights} disabled={busy} onChange={e => setRights(e.target.checked)} /> I have permission to stream or embed every listed movie.</label>
    <button className="btn" disabled={busy || !rights || !raw.trim()} onClick={save}>{busy ? 'Validating & saving…' : 'Import & save sources'}</button>
    {error && <div role="alert" className="err">{error}</div>}
    {result && <div role="status"><div className="pill ok">Saved {result.saved.length} · Skipped {result.skipped.length}</div>{result.saved.length > 0 && <div className="hint">Saved IDs: {result.saved.join(', ')}</div>}{result.skipped.length > 0 && <div className="hint">Existing manual sources retained: {result.skipped.join(', ')}</div>}</div>}
  </div></div>;
}
