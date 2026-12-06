declare module "monetag-tg-sdk" {
  const createAdHandler: (zoneId: string | number) => (arg?: unknown) => Promise<unknown>;
  export default createAdHandler;
}
