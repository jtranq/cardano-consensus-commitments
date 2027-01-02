(* Structural equivalence of the CIP's adjacent-pair reduction and the
   streaming alternatives in readiness/forecast/Carry.hs. Leaves are
   already in ordinal order. The binary operation has no assumed laws. *)
From Coq Require Import List Arith Lia.
Import ListNotations.

Section Reduction.
Context {A : Type} (pair : A -> A -> A).

(* Reference. One round keeps a final unmatched node unchanged. *)
Fixpoint pairs (xs : list A) : list A :=
  match xs with
  | x :: y :: rest => pair x y :: pairs rest
  | rest => rest
  end.

Fixpoint levels (fuel : nat) (xs : list A) : option A :=
  match xs with
  | [] => None
  | [x] => Some x
  | _ => match fuel with
         | 0 => None
         | S k => levels k (pairs xs)
         end
  end.

(* A temporary proof representation with explicit empty heights.
   Height zero comes first. *)
Definition forest := list (option A).
Fixpoint insert (x : A) (f : forest) : forest :=
  match f with
  | [] => [Some x]
  | None :: rest => Some x :: rest
  | Some l :: rest => None :: insert (pair l x) rest
  end.

Fixpoint feed (xs : list A) (f : forest) : forest :=
  match xs with
  | [] => f
  | x :: rest => feed rest (insert x f)
  end.

Definition combine (l : A) (r : option A) :=
  match r with Some x => Some (pair l x) | None => Some l end.

Fixpoint foldForest (f : forest) (right : option A) : option A :=
  match f with
  | [] => right
  | None :: rest => foldForest rest right
  | Some l :: rest => foldForest rest (combine l right)
  end.

Lemma orphan : forall f x, foldForest (insert x f) None = foldForest f (Some x).
Proof.
  induction f as [|[l|] rest IH]; intro x; simpl; auto.
Qed.

(* Feeding two siblings advances the next height exactly once. *)
Lemma one_level : forall xs f,
  foldForest (feed xs (None :: f)) None = foldForest (feed (pairs xs) f) None.
Proof.
  fix IH 1. intros [|x [|y rest]] f.
  - reflexivity.
  - simpl. symmetry. apply orphan.
  - simpl. apply IH.
Qed.

Lemma level_bound : forall xs, length (pairs xs) <= length xs.
Proof.
  fix IH 1. intros [|x [|y rest]]; simpl; try lia.
  specialize (IH rest). lia.
Qed.

Lemma levels_correct : forall k xs, length xs <= k ->
  levels k xs = foldForest (feed xs []) None.
Proof.
  induction k as [|k IH]; intros xs H.
  - destruct xs; simpl in H; [reflexivity | lia].
  - destruct xs as [|x [|y rest]]; try reflexivity.
    change (levels k (pairs (x :: y :: rest)) =
            foldForest (feed (x :: y :: rest) [None]) None).
    rewrite one_level. apply IH.
    pose proof (level_bound rest). simpl in *. lia.
Qed.

Lemma no_timeout : forall k xs, length xs <= k ->
  levels k xs = None -> xs = [].
Proof.
  induction k as [|k IH]; intros xs H E.
  - destruct xs; simpl in H; [reflexivity | lia].
  - destruct xs as [|x [|y rest]]; [reflexivity | discriminate |].
    change (levels k (pair x y :: pairs rest) = None) in E.
    pose proof (level_bound rest). simpl in H.
    apply IH in E; [discriminate | simpl; lia].
Qed.

(* Omit empty heights and recover them from the count. The impossible
   branch of push is explicit so that a failed insertion cannot pass. *)
Fixpoint count (f : forest) : nat :=
  match f with
  | [] => 0
  | None :: rest => 2 * count rest
  | Some _ :: rest => S (2 * count rest)
  end.

Fixpoint peaks (f : forest) : list A :=
  match f with
  | [] => []
  | None :: rest => peaks rest
  | Some x :: rest => x :: peaks rest
  end.

Fixpoint push (n : nat) (right : A) (stack : list A) : option (list A) :=
  if Nat.even n then Some (right :: stack)
  else match stack with
       | [] => None
       | l :: more => push (Nat.div2 n) (pair l right) more
       end.

Fixpoint stream (xs : list A) (n : nat) (stack : list A) : option (list A) :=
  match xs with
  | [] => Some stack
  | x :: rest =>
      match push n x stack with
      | Some next => stream rest (S n) next
      | None => None
      end
  end.

Fixpoint finish (stack : list A) (right : option A) : option A :=
  match stack with
  | [] => right
  | l :: more => finish more (combine l right)
  end.

Lemma inserted : forall f x, count (insert x f) = S (count f).
Proof.
  induction f as [|[l|] rest IH]; intro x; simpl; try reflexivity.
  rewrite IH. lia.
Qed.

Lemma push_correct : forall f x,
  push (count f) x (peaks f) = Some (peaks (insert x f)).
Proof.
  induction f as [|[l|] rest IH]; intro x; [reflexivity| |].
  - change (push (S (2 * count rest)) x (l :: peaks rest) =
            Some (peaks (insert (pair l x) rest))).
    unfold push at 1; fold push.
    rewrite Nat.div2_succ_double, Nat.even_succ, Nat.odd_mul.
    apply IH.
  - change (push (2 * count rest) x (peaks rest) = Some (x :: peaks rest)).
    destruct (peaks rest); unfold push at 1; rewrite Nat.even_mul; reflexivity.
Qed.

Lemma stream_correct : forall xs f,
  stream xs (count f) (peaks f) = Some (peaks (feed xs f)).
Proof.
  induction xs as [|x rest IH]; intros f; [reflexivity|].
  cbn [feed stream]. rewrite push_correct, <- inserted with (x := x). apply IH.
Qed.

Lemma finish_correct : forall f right, finish (peaks f) right = foldForest f right.
Proof.
  induction f as [|[l|] rest IH]; intro right; simpl; auto.
Qed.

Lemma feed_count : forall xs f, count (feed xs f) = length xs + count f.
Proof.
  induction xs as [|x rest IH]; intro f; [reflexivity |].
  cbn [feed length]. rewrite IH, inserted. lia.
Qed.

Lemma peak_bound : forall f, 2 ^ length (peaks f) <= S (count f).
Proof.
  induction f as [|[l|] rest IH]; simpl; lia.
Qed.

Theorem forecast_equivalence : forall xs,
  exists stack, stream xs 0 [] = Some stack /\
                2 ^ length stack <= S (length xs) /\
                finish stack None = levels (length xs) xs /\
                (finish stack None = None -> xs = []).
Proof.
  intro xs. exists (peaks (feed xs [])). repeat split.
  - exact (stream_correct xs []).
  - pose proof (peak_bound (feed xs [])) as H.
    rewrite feed_count, Nat.add_0_r in H. exact H.
  - rewrite finish_correct, levels_correct; auto.
  - rewrite finish_correct, <- levels_correct with (k := length xs); auto.
    apply no_timeout. reflexivity.
Qed.
End Reduction.

Print Assumptions forecast_equivalence.
