(program 1.0.0
  (lam datum (lam redeemer (lam ctx
    [(lam sum
      (force [[[(force (builtin ifThenElse))
        [[(builtin equalsInteger) [[sum sum] [(builtin unIData) datum]]] [(builtin unIData) redeemer]]]
        (delay (con unit ()))]
        (delay (error))]))
     (lam self (lam n
       (force [[[(force (builtin ifThenElse))
         [[(builtin equalsInteger) n] (con integer 0)]]
         (delay (con integer 0))]
         (delay [[(builtin addInteger) n] [[self self] [[(builtin subtractInteger) n] (con integer 1)]]])])))]
  ))))
