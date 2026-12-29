export const CATEGORIES = [
  'All',
  'Pizza',
  'Biryani',
  'Burgers',
  'North Indian',
  'Chinese',
  'Desserts',
];

const THEMES = [
  {
    gradient: 'from-rose-500 to-orange-500',
    cuisines: ['Pizza', 'Italian', 'Fast Food'],
    rating: 4.5,
    eta: '25-30 min',
    costForTwo: '₹500 for two',
    offer: '40% OFF up to ₹80',
  },
  {
    gradient: 'from-amber-500 to-red-500',
    cuisines: ['Biryani', 'North Indian', 'Kebabs'],
    rating: 4.4,
    eta: '20-25 min',
    costForTwo: '₹450 for two',
    offer: '₹125 OFF above ₹299',
  },
  {
    gradient: 'from-emerald-500 to-teal-600',
    cuisines: ['Burgers', 'Chinese', 'Beverages'],
    rating: 4.3,
    eta: '18-24 min',
    costForTwo: '₹380 for two',
    offer: 'FREE delivery',
  },
  {
    gradient: 'from-violet-500 to-fuchsia-500',
    cuisines: ['Desserts', 'Bakery', 'Pizza'],
    rating: 4.7,
    eta: '22-28 min',
    costForTwo: '₹350 for two',
    offer: '20% OFF',
  },
];

const DISH_TEMPLATES = [
  {
    category: 'Pizza',
    name: 'Margherita Pizza',
    price: 249,
    veg: true,
    description: 'Classic hand-tossed crust with fresh basil and mozzarella.',
  },
  {
    category: 'Pizza',
    name: 'Farmhouse Supreme',
    price: 349,
    veg: true,
    description: 'Loaded with bell peppers, olives, onions, and grilled mushrooms.',
  },
  {
    category: 'Biryani',
    name: 'Hyderabadi Dum Biryani',
    price: 299,
    veg: false,
    description: 'Aromatic basmati rice layered with saffron and spiced gravy.',
  },
  {
    category: 'Biryani',
    name: 'Subz Nizami Biryani',
    price: 259,
    veg: true,
    description: 'Fragrant slow-cooked vegetable biryani served with mirchi salan.',
  },
  {
    category: 'North Indian',
    name: 'Paneer Butter Masala',
    price: 279,
    veg: true,
    description: 'Creamy tomato-cashew curry simmered with soft cottage cheese cubes.',
  },
  {
    category: 'Burgers',
    name: 'Crispy Smash Burger',
    price: 189,
    veg: true,
    description: 'Golden herb patty, melted cheddar, lettuce, and house sauce.',
  },
  {
    category: 'Chinese',
    name: 'Schezwan Hakka Noodles',
    price: 219,
    veg: true,
    description: 'Wok-tossed noodles with crunchy veggies and fiery Schezwan glaze.',
  },
  {
    category: 'Desserts',
    name: 'Molten Choco Lava Cake',
    price: 129,
    veg: true,
    description: 'Warm chocolate cake with a rich gooey fudge center.',
  },
];

function hashString(str) {
  let hash = 0;
  for (let i = 0; i < str.length; i += 1) {
    hash = (hash * 31 + str.charCodeAt(i)) >>> 0;
  }
  return hash;
}

export function enrichRestaurant(rest) {
  const hash = hashString(rest.id || rest.name || 'rest');
  const theme = THEMES[hash % THEMES.length];
  return {
    ...rest,
    ...theme,
    rating: Number((theme.rating + ((hash % 4) - 1) * 0.1).toFixed(1)),
  };
}

export function getMenuForRestaurant(restaurantId) {
  const hash = hashString(restaurantId || 'default');
  return DISH_TEMPLATES.map((dish, idx) => ({
    ...dish,
    id: `${restaurantId}-dish-${idx}`,
    price: dish.price + ((hash + idx) % 3) * 10,
  }));
}
