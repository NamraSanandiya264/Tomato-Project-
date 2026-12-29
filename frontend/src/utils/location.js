export function randomNearbyLocation(
  centerLat = 23.0225,
  centerLng = 72.5714,
  maxOffsetDeg = 0.025,
) {
  const angle = Math.random() * 2 * Math.PI;
  const radius = Math.sqrt(Math.random()) * maxOffsetDeg;
  const dLat = Math.sin(angle) * radius;
  const dLng = Math.cos(angle) * radius;
  return {
    lat: Number(Math.max(-90, Math.min(90, centerLat + dLat)).toFixed(6)),
    lng: Number(Math.max(-180, Math.min(180, centerLng + dLng)).toFixed(6)),
  };
}

export function formatCurrency(amount) {
  const num = Number(amount || 0);
  return `₹${num.toFixed(num % 1 === 0 ? 0 : 2)}`;
}
