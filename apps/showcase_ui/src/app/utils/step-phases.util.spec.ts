import { phaseShares, slowestPhase, sumPhases } from './step-phases.util';

describe('step phases', () => {
  const phases = { total_s: 8, seconds: { ai: 1.2, read: 4.1, capture: 0.6, other: 0.01 }, counts: { capture: 3, read: 1 } };

  it('lists the measured parts in order and drops the ones too small to see', () => {
    expect(phaseShares(phases).map((s) => s.key)).toEqual(['ai', 'capture', 'read']);
    expect(phaseShares(phases)[1].count).toBe(3);
    expect(slowestPhase(phases)).toBe('read');
  });

  it('adds up steps under one header', () => {
    const sum = sumPhases([{ extra_metadata: { phases } }, { extra_metadata: { phases } }, {}]);
    expect(sum?.total_s).toBe(16);
    expect(sum?.counts['capture']).toBe(6);
  });

  it('has nothing for a run recorded before the clock', () => {
    expect(sumPhases([{ extra_metadata: {} }])).toBeNull();
    expect(phaseShares(null)).toEqual([]);
  });
});
