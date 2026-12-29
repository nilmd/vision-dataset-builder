import {describe,it,expect} from 'vitest';
import {splitCounts} from './api';
describe('split defaults',()=>{it('produces the 40/8 pilot split for 48 samples',()=>expect(splitCounts(48)).toEqual({train:40,validation:8,test:0}));it('preserves the total for other dataset sizes',()=>{const s=splitCounts(13);expect(s.train+s.validation+s.test).toBe(13)})});
