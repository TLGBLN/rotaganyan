import frozen from "./frozen-model.json";

export const SADE7_EFFECTIVE_DATE = "2026-12-03";
export const SADE7_EFFECTIVE_AT = "2026-12-03T00:00:00+03:00";
export const SADE7_VERSION = frozen.version;
export const SADE7_GROUPS = frozen.groups;

/** Staging-only: the caller must supply a verified PIT feature vector.
 * Do not connect to publication before end-to-end parity and build checks.
 */
export function sade7DateEligible(raceDate: string, asOf: Date): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(raceDate)
    && raceDate >= SADE7_EFFECTIVE_DATE
    && Number.isFinite(asOf.getTime())
    && asOf.getTime() >= Date.parse(SADE7_EFFECTIVE_AT);
}
export type Sade7Input = {
  no: number;
  values: readonly number[];
  valid: readonly boolean[];
};
type Spec = [string, number[][][], number[]];
const specs = frozen.specs as unknown as Spec[];
/** Exact surface; same or near distance. Ground preference follows the tested
 * Python policy: matching known ground, then unknown, then other same-surface
 * near-distance observations. No hipodrome equality requirement.
 */
export function eligibleHistory<T extends { surface: string; distance: number; ground: string | null }>(
  history: readonly T[], target: { surface: string; distance: number; ground: string | null },
): T[] {
  const near = history.filter(x => x.surface === target.surface && Math.abs(x.distance-target.distance) <= 200);
  if (target.ground === null) return near;
  const matching=near.filter(x=>x.ground===target.ground);
  const unknown=near.filter(x=>x.ground===null);
  return matching.length ? matching : unknown.length ? unknown : near;
}
/** Python center_valid -> compact -> group dot product -> stable softmax.
 * values must already be in frozen.features order; missing is explicit valid=false.
 * This function does not produce raw features or fetch data.
 */
export function scoreSade7(rows: readonly Sade7Input[], hasTempoForecast: boolean) {
  if (!rows.length || new Set(rows.map(r=>r.no)).size!==rows.length) throw new Error("Invalid field");
  const ordered=[...rows].sort((a,b)=>a.no-b.no);
  for (const r of ordered) {
    if (r.values.length!==43 || r.valid.length!==43 || !r.values.every(Number.isFinite)) throw new Error("Invalid feature vector");
  }
  const masks=ordered.map(r=>r.valid.map((v,i)=>v && (hasTempoForecast || i<32 || i>34)));
  const means=frozen.features.map((_,i)=>{
    let n=0,s=0;
    ordered.forEach((r,j)=>{if(masks[j][i]) {n++;s+=r.values[i];}});
    return n?s/n:0;
  });
  const output=ordered.map((r,j)=>{
    const groups:Record<string,number>={};
    for (const [name,clusters,coef] of specs) {
      if (!frozen.groups.includes(name)) continue;
      groups[name]=clusters.reduce((total,cluster,k)=>{
        let n=0,s=0;
        for (const [i,sign] of cluster) {
          if (masks[j][i]) { n++; s+=(r.values[i]-means[i])/frozen.sd[i]*sign; }
        }
        return total+(n?s/n:0)*coef[k];
      },0);
    }
    const logit=frozen.groups.reduce((s,g,i)=>s+groups[g]*frozen.weights[i],0);
    if(!Number.isFinite(logit)) throw new Error("Nonfinite score");
    return {no:r.no,groups,logit};
  });
  const max=Math.max(...output.map(r=>r.logit));
  const sum=output.reduce((s,r)=>s+Math.exp(r.logit-max),0);
  return output.map(r=>({...r,p:Math.exp(r.logit-max)/sum}))
    .sort((a,b)=>b.logit-a.logit || a.no-b.no)
    .map((r,i)=>({...r,rank:i+1}));
}
