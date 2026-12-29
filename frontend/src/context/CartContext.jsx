import React, { createContext, useCallback, useContext, useMemo, useState } from 'react';

const CartContext = createContext(null);

export function CartProvider({ children }) {
  const [restaurant, setRestaurant] = useState(null);
  const [items, setItems] = useState([]);

  const addItem = useCallback((targetRestaurant, dish) => {
    setRestaurant((prevRest) => {
      if (prevRest && prevRest.id !== targetRestaurant.id) {
        setItems([{ name: dish.name, price: dish.price, qty: 1, veg: dish.veg }]);
        return targetRestaurant;
      }
      setItems((prevItems) => {
        const existing = prevItems.find((i) => i.name === dish.name);
        if (existing) {
          return prevItems.map((i) =>
            i.name === dish.name ? { ...i, qty: i.qty + 1 } : i,
          );
        }
        return [
          ...prevItems,
          { name: dish.name, price: dish.price, qty: 1, veg: dish.veg },
        ];
      });
      return targetRestaurant;
    });
  }, []);

  const decrementItem = useCallback((dishName) => {
    setItems((prevItems) => {
      const updated = prevItems
        .map((i) => (i.name === dishName ? { ...i, qty: i.qty - 1 } : i))
        .filter((i) => i.qty > 0);
      if (updated.length === 0) {
        setRestaurant(null);
      }
      return updated;
    });
  }, []);

  const clearCart = useCallback(() => {
    setItems([]);
    setRestaurant(null);
  }, []);

  const summary = useMemo(() => {
    const count = items.reduce((sum, item) => sum + item.qty, 0);
    const total = Number(
      items.reduce((sum, item) => sum + item.price * item.qty, 0).toFixed(2),
    );
    return { count, total };
  }, [items]);

  return (
    <CartContext.Provider
      value={{
        restaurant,
        items,
        itemCount: summary.count,
        total: summary.total,
        addItem,
        decrementItem,
        clearCart,
      }}
    >
      {children}
    </CartContext.Provider>
  );
}

export function useCart() {
  const ctx = useContext(CartContext);
  if (!ctx) throw new Error('useCart must be used inside CartProvider');
  return ctx;
}
