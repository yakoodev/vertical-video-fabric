import { useQuery } from "@tanstack/react-query";
import { usersApi, type CurrentUser } from "@/api/users";

export const currentUserKey = ["me"] as const;

export function useCurrentUser() {
  const query = useQuery<CurrentUser>({
    queryKey: currentUserKey,
    queryFn: usersApi.me,
    staleTime: 60_000,
    retry: false,
  });
  return {
    user: query.data ?? null,
    isAdmin: query.data ? query.data.is_admin : true,
    isLoading: query.isLoading,
    refetch: query.refetch,
  };
}
