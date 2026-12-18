import { useMemo } from 'react';
import { useQueries, useQuery } from '@tanstack/react-query';
import { platformApi } from '../../services/api';
import type { Level, Structure } from '../../types';

export interface LevelOrderEntry {
  sortOrder: number;
  structureName: string;
  name: string;
}

export function useSiteSpatialHierarchy(siteId?: number) {
  const structuresQuery = useQuery({
    queryKey: ['structures', siteId],
    queryFn: ({ signal }) => platformApi.structures(siteId!, signal),
    enabled: Boolean(siteId),
    staleTime: 60_000,
  });

  const structures: Structure[] = useMemo(
    () => structuresQuery.data?.structures ?? [],
    [structuresQuery.data?.structures],
  );

  const levelQueries = useQueries({
    queries: structures.map((structure) => ({
      queryKey: ['structure-levels', siteId, structure.id] as const,
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        platformApi.structureLevels(structure.id, siteId!, signal),
      enabled: Boolean(siteId && structure.id),
      staleTime: 60_000,
    })),
  });

  const levelsByStructure = useMemo(() => {
    const map = new Map<number, Level[]>();
    structures.forEach((structure, index) => {
      const levels = [...(levelQueries[index]?.data?.levels ?? [])].sort(
        (a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name, undefined, { numeric: true }),
      );
      map.set(structure.id, levels);
    });
    return map;
  }, [structures, levelQueries]);

  const allLevels = useMemo(() => {
    const result: Level[] = [];
    for (const structure of structures) {
      result.push(...(levelsByStructure.get(structure.id) ?? []));
    }
    return result;
  }, [structures, levelsByStructure]);

  const levelOrderMap = useMemo(() => {
    const map = new Map<number, LevelOrderEntry>();
    for (const structure of structures) {
      for (const level of levelsByStructure.get(structure.id) ?? []) {
        map.set(level.id, {
          sortOrder: level.sort_order,
          structureName: structure.name,
          name: level.name,
        });
      }
    }
    return map;
  }, [structures, levelsByStructure]);

  const levelsLoading = levelQueries.some((q) => q.isLoading);
  const levelsError = levelQueries.some((q) => q.isError);

  const refetch = () => {
    void structuresQuery.refetch();
    for (const query of levelQueries) {
      void query.refetch();
    }
  };

  return {
    structures,
    levelsByStructure,
    allLevels,
    levelOrderMap,
    isLoading: structuresQuery.isLoading,
    isError: structuresQuery.isError,
    levelsLoading,
    levelsError,
    refetch,
  };
}
