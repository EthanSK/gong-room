// Both preview pages follow the send hook's measured range for this strike.
// Keep alternating A/B even when the upward range is zero. — GPT-6.3 Astra
function varyStrike(strikes, limit, last) {
  const index = last ? 1 - last.index : 0;
  const upper = strikes[index].upCents ?? limit;
  const offsets = [];
  for (let c = -limit; c <= upper; c++) {
    if (Math.abs(c) >= 2) offsets.push(c);
  }
  const spaced = offsets.filter(c => !last || Math.abs(c - last.cents) >= Math.min(6, limit / 2));
  const choices = spaced.length ? spaced : offsets;
  return { index, cents: choices[Math.floor(Math.random() * choices.length)] };
}
