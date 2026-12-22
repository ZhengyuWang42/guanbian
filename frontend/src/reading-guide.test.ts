import { describe, expect, it } from 'vitest';
import { updateWeight } from './ReadingGuide';

describe('Reading guide', () => {
    it('computes a local gradient independently of the optimizer step and shows overshooting', () => {
        expect(updateWeight(0)).toEqual({gradient:12,weight:1,prediction:6,loss:2});
        expect(updateWeight(0.02)).toEqual({gradient:12,weight:0.76,prediction:4.56,loss:0.1568});
        expect(updateWeight(0.06)).toEqual({gradient:12,weight:0.28,prediction:1.68,loss:2.6912});
        expect(updateWeight(1/36).loss).toBe(0);
    });
});
