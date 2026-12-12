-- DB のコンテナを初めて起動したときだけ実行される（データのボリュームが空のとき）。
-- テストは本番用（saferoute）とは別のデータベースを使い、中身を消しても困らないようにする。
CREATE DATABASE saferoute_test;
\c saferoute_test
CREATE EXTENSION IF NOT EXISTS postgis;
