import { describe, it, expect } from 'vitest';
import {
  GOVERNANCE_NAV_SECTIONS, nav, filterNavByEdition, groupNav, itemMatchesPath, groupHasActive,
  FROZEN_SURFACE_PATHS, isFrozenSurfacePath,
} from '../nav.js';

/**
 * 2026-12-13 导航收窄（批次 3）的守卫：
 *  - 主线组 = 12 项（个人版：首页2 + 执行3 + 治理2 + 能力2 + 运维2 + 系统1）
 *  - 折叠组标记 collapsible 且默认不渲染标题为普通 section
 *  - Delegations 必须在「治理」组（治理控制面第一入口），不能回退到执行组
 *  - 旧路径别名（matchPaths）仍归组、仍能点亮激活项
 */

const personal = () => filterNavByEdition(nav, 'personal', {});
const groupsOf = (items) => groupNav(items);

describe('nav narrowing: 分组结构', () => {
  it('个人版分组合法：每组非空、collapsible 只出现在折叠组', () => {
    const groups = groupsOf(personal());
    expect(groups.length).toBeGreaterThan(0);
    for (const g of groups) {
      expect(g.items.length).toBeGreaterThan(0);
    }
    // 主线组（首页/执行/治理/能力/运维/系统）不可折叠
    const mainline = groups.filter((g) => !g.collapsible).map((g) => g.section);
    expect(mainline).toEqual([
      'nav.group.home',
      'nav.group.run',
      'nav.group.governance',
      'nav.group.capability',
      'nav.group.operate',
      'nav.group.system',
    ]);
  });

  it('主线 12 项（个人版）', () => {
    const total = groupsOf(personal())
      .filter((g) => !g.collapsible)
      .reduce((n, g) => n + g.items.length, 0);
    expect(total).toBe(12);
  });

  it('Delegations 在「治理」组且排第一（治理控制面第一入口）', () => {
    const gov = groupsOf(personal()).find((g) => g.section === 'nav.group.governance');
    expect(gov).toBeTruthy();
    expect(gov.items[0].to).toBe('/run/delegations');
    // 回归：不能在执行组里重复出现
    const run = groupsOf(personal()).find((g) => g.section === 'nav.group.run');
    expect(run.items.some((i) => i.to === '/run/delegations')).toBe(false);
  });

  it('折叠组在个人版隐藏企业项后仍非空', () => {
    const groups = groupsOf(personal());
    const folded = groups.filter((g) => g.collapsible).map((g) => g.section);
    expect(folded).toContain('nav.group.capabilityMore');
    expect(folded).toContain('nav.group.memory');
    expect(folded).toContain('nav.group.operateMore');
    expect(folded).toContain('nav.group.other');
    expect(folded).toContain('nav.group.systemMore');
    // 企业专属管理组整组消失（个人版）
    expect(folded).not.toContain('nav.group.admin');
  });

  it('企业版可见管理组（折叠）', () => {
    const groups = groupsOf(filterNavByEdition(nav, 'enterprise', {}));
    const admin = groups.find((g) => g.section === 'nav.group.admin');
    expect(admin).toBeTruthy();
    expect(admin.collapsible).toBe(true);
    expect(admin.items.length).toBeGreaterThan(0);
  });
});

describe('nav narrowing: 激活匹配', () => {
  it('精确与前缀匹配', () => {
    expect(itemMatchesPath({ to: '/run' }, '/run')).toBe(true);
    expect(itemMatchesPath({ to: '/run' }, '/run/agents')).toBe(true);
    expect(itemMatchesPath({ to: '/run' }, '/runner')).toBe(false);
  });

  it('matchPaths 旧路径别名归组', () => {
    expect(itemMatchesPath({ to: '/run/workflow', matchPaths: ['/workflow-editor'] }, '/workflow-editor')).toBe(true);
    expect(itemMatchesPath({ to: '/capability/skills', matchPaths: ['/tools', '/skill-editor'] }, '/skill-editor')).toBe(true);
  });

  it('groupHasActive：当前页所在折叠组默认展开的判据', () => {
    const groups = groupsOf(personal());
    const memory = groups.find((g) => g.section === 'nav.group.memory');
    expect(groupHasActive(memory, '/memory/search')).toBe(true);
    expect(groupHasActive(memory, '/memory/graph')).toBe(true);
    expect(groupHasActive(memory, '/run')).toBe(false);
    const capabilityMore = groups.find((g) => g.section === 'nav.group.capabilityMore');
    expect(groupHasActive(capabilityMore, '/tools')).toBe(true); // 旧别名
  });

  it('全部 nav 项都有唯一 to（没有重复入口）', () => {
    const targets = nav.filter((n) => n.to).map((n) => n.to);
    expect(new Set(targets).size).toBe(targets.length);
  });
});

describe('nav governance profile: 产品面收敛', () => {
  it('governance profile 只保留治理主线分组（个人版）', () => {
    const sections = groupsOf(filterNavByEdition(nav, 'personal', {}, 'governance'))
      .map((g) => g.section);
    const expected = [...GOVERNANCE_NAV_SECTIONS].filter((s) => s !== 'nav.group.admin');
    expect(sections).toEqual(expected);
    for (const hidden of [
      'nav.group.capabilityMore', 'nav.group.memory', 'nav.group.operateMore',
      'nav.group.other', 'nav.group.systemMore', 'nav.group.admin',
    ]) {
      expect(sections).not.toContain(hidden);
    }
  });

  it('governance profile 企业版保留管理组但同样隐藏旧折叠组', () => {
    const sections = groupsOf(filterNavByEdition(nav, 'enterprise', {}, 'governance'))
      .map((g) => g.section);
    expect(sections).toEqual([...GOVERNANCE_NAV_SECTIONS]);
    expect(sections).not.toContain('nav.group.memory');
    expect(sections).not.toContain('nav.group.capabilityMore');
  });

  it('governance profile 不改变治理组第一入口与路由深链', () => {
    const groups = groupsOf(filterNavByEdition(nav, 'personal', {}, 'governance'));
    const gov = groups.find((g) => g.section === 'nav.group.governance');
    expect(gov.items[0].to).toBe('/run/delegations');
    expect(nav.some((item) => item.to === '/memory')).toBe(true);
  });
});

describe('nav governance profile: 旧 surface 冻结（可逆）', () => {
  it('默认冻结记忆/市场/演化深链，且前缀不误伤其他路由', () => {
    for (const path of [
      '/memory', '/memory/search', '/search', '/vector', '/knowledge-graph',
      '/capability/market', '/skill-market', '/capability/evolve', '/evolve', '/evolution-history',
    ]) {
      expect(isFrozenSurfacePath(path)).toBe(true);
    }
    expect(isFrozenSurfacePath('/run/delegations')).toBe(false);
    expect(isFrozenSurfacePath('/capability/agents')).toBe(false);
    expect(isFrozenSurfacePath('/memoryx')).toBe(false);
    expect(isFrozenSurfacePath('/capability/evolvex')).toBe(false);
  });

  it('full profile 恢复全部旧 surface', () => {
    for (const path of FROZEN_SURFACE_PATHS) {
      expect(isFrozenSurfacePath(path, 'full')).toBe(false);
      expect(isFrozenSurfacePath(path, 'governance')).toBe(true);
    }
  });
});
