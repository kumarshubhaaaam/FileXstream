export default function Logo({ size = 28 }: { size?: number }) {
  return <img className="logo" src={size > 64 ? "/logo-192.png" : "/logo-96.png"} width={size} height={size} alt="File XStream" />;
}
